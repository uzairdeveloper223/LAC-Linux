#include "lac.h"

#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <zlib.h>

/* ------------------------------------------------------------------ assets */
/* A small zip reader over the APK. Android's libandroid reads assets the same
   way; this one gives the loader a working AAssetManager surface. */

typedef struct {
    char name[512];
    uint32_t method;
    uint64_t comp_size;
    uint64_t size;
    uint64_t header_offset;
} zip_entry;

static zip_entry *g_entries;
static int g_entry_count;
static char g_apk[1024];
static FILE *g_apk_file;

static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint32_t rd32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

void lac_shim_set_apk(const char *apk_path) {
    if (g_entries) { free(g_entries); g_entries = NULL; }
    g_entry_count = 0;
    if (g_apk_file) { fclose(g_apk_file); g_apk_file = NULL; }
    if (!apk_path) return;
    snprintf(g_apk, sizeof(g_apk), "%s", apk_path);
    g_apk_file = fopen(g_apk, "rb");
    if (!g_apk_file) return;
    if (fseek(g_apk_file, 0, SEEK_END) != 0) return;
    long size = ftell(g_apk_file);
    if (size < 22) return;
    long tail = size > 65557 ? 65557 : size;
    uint8_t *buf = malloc((size_t)tail);
    if (!buf) return;
    fseek(g_apk_file, size - tail, SEEK_SET);
    if (fread(buf, 1, (size_t)tail, g_apk_file) != (size_t)tail) { free(buf); return; }
    long eocd = -1;
    for (long i = tail - 22; i >= 0; i--) {
        if (rd32(buf + i) == 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) { free(buf); return; }
    int count = rd16(buf + eocd + 10);
    uint32_t cd_size = rd32(buf + eocd + 12);
    uint32_t cd_off = rd32(buf + eocd + 16);
    free(buf);
    uint8_t *cd = malloc(cd_size);
    if (!cd) return;
    fseek(g_apk_file, (long)cd_off, SEEK_SET);
    if (fread(cd, 1, cd_size, g_apk_file) != cd_size) { free(cd); return; }
    g_entries = calloc((size_t)count, sizeof(zip_entry));
    if (!g_entries) { free(cd); return; }
    uint32_t pos = 0;
    for (int i = 0; i < count && pos + 46 <= cd_size; i++) {
        if (rd32(cd + pos) != 0x02014b50) break;
        uint16_t name_len = rd16(cd + pos + 28);
        uint16_t extra_len = rd16(cd + pos + 30);
        uint16_t comment_len = rd16(cd + pos + 32);
        zip_entry *e = &g_entries[g_entry_count];
        size_t copy = name_len < sizeof(e->name) - 1 ? name_len : sizeof(e->name) - 1;
        memcpy(e->name, cd + pos + 46, copy);
        e->name[copy] = '\0';
        e->method = rd16(cd + pos + 10);
        e->comp_size = rd32(cd + pos + 20);
        e->size = rd32(cd + pos + 24);
        e->header_offset = rd32(cd + pos + 42);
        g_entry_count++;
        pos += 46u + name_len + extra_len + comment_len;
    }
    free(cd);
}

static zip_entry *find_entry(const char *name) {
    for (int i = 0; i < g_entry_count; i++)
        if (strcmp(g_entries[i].name, name) == 0) return &g_entries[i];
    return NULL;
}

int lac_asset_exists(const char *path) { return find_entry(path) != NULL; }

long lac_asset_read(const char *path, void **data) {
    zip_entry *e = find_entry(path);
    if (!e || !g_apk_file) return -1;
    uint8_t header[30];
    fseek(g_apk_file, (long)e->header_offset, SEEK_SET);
    if (fread(header, 1, sizeof(header), g_apk_file) != sizeof(header)) return -1;
    if (rd32(header) != 0x04034b50) return -1;
    uint16_t name_len = rd16(header + 26);
    uint16_t extra_len = rd16(header + 28);
    long data_off = (long)e->header_offset + 30 + name_len + extra_len;
    uint8_t *comp = malloc((size_t)e->comp_size + 1);
    if (!comp) return -1;
    fseek(g_apk_file, data_off, SEEK_SET);
    if (fread(comp, 1, (size_t)e->comp_size, g_apk_file) != e->comp_size) { free(comp); return -1; }
    uint8_t *out = malloc((size_t)e->size + 1);
    if (!out) { free(comp); return -1; }
    if (e->method == 0) {
        memcpy(out, comp, (size_t)e->size);
    } else {
        uLongf dest = (uLongf)e->size;
        if (uncompress(out, &dest, comp, (uLong)e->comp_size) != Z_OK) { free(comp); free(out); return -1; }
    }
    free(comp);
    if (data) *data = out;
    else free(out);
    return (long)e->size;
}

long lac_asset_size(const char *path) {
    zip_entry *e = find_entry(path);
    return e ? (long)e->size : -1;
}

/* AAsset / AAssetManager calls the engine makes. */
typedef struct { long length; long pos; uint8_t *data; } lac_asset;

static lac_asset *asset_open(const char *name, long *length) {
    void *data = NULL;
    long size = lac_asset_read(name, &data);
    if (size < 0) return NULL;
    lac_asset *asset = calloc(1, sizeof(lac_asset));
    if (!asset) { free(data); return NULL; }
    asset->length = size;
    asset->data = data;
    if (length) *length = size;
    return asset;
}

static void *am_from_java(void *env, void *manager) { (void)env; return manager; }
static void *am_open(void *manager, const char *name, int mode) {
    (void)manager; (void)mode;
    return asset_open(name, NULL);
}
static const void *am_open_dir(void *m, const char *d, int mode) { (void)m; (void)d; (void)mode; return NULL; }
static void am_close_dir(void *d) { (void)d; }
static const char *dir_next(void *d) { (void)d; return NULL; }
static long asset_get_length(void *a) { return a ? ((lac_asset *)a)->length : 0; }
static long asset_get_remaining(void *a) { return a ? ((lac_asset *)a)->length - ((lac_asset *)a)->pos : 0; }
static int asset_read(void *a, void *buf, int count) {
    lac_asset *asset = a;
    if (!asset || count <= 0) return 0;
    long left = asset->length - asset->pos;
    int n = count < left ? count : (int)left;
    memcpy(buf, asset->data + asset->pos, (size_t)n);
    asset->pos += n;
    return n;
}
static int asset_seek(void *a, long offset, int whence) {
    lac_asset *asset = a;
    if (!asset) return -1;
    long pos = offset;
    if (whence == SEEK_CUR) pos = asset->pos + offset;
    else if (whence == SEEK_END) pos = asset->length + offset;
    if (pos < 0 || pos > asset->length) return -1;
    asset->pos = pos;
    return 0;
}
static void asset_close(void *a) {
    lac_asset *asset = a;
    if (!asset) return;
    free(asset->data);
    free(asset);
}
static const void *asset_get_buffer(void *a) { return a ? ((lac_asset *)a)->data : NULL; }

typedef struct { const char *name; void *fn; } entry;

void *lac_asset_open(const char *name, long *length) {
    (void)length;
    static const entry table[] = {
        {"AAssetManager_fromJava", (void *)am_from_java},
        {"AAssetManager_open", (void *)am_open},
        {"AAssetManager_openDir", (void *)am_open_dir},
        {"AAssetDir_close", (void *)am_close_dir},
        {"AAssetDir_getNextFileName", (void *)dir_next},
        {"AAsset_getLength", (void *)asset_get_length},
        {"AAsset_getRemainingLength", (void *)asset_get_remaining},
        {"AAsset_read", (void *)asset_read},
        {"AAsset_seek", (void *)asset_seek},
        {"AAsset_close", (void *)asset_close},
        {"AAsset_getBuffer", (void *)asset_get_buffer},
    };
    for (size_t i = 0; i < sizeof(table) / sizeof(table[0]); i++)
        if (strcmp(table[i].name, name) == 0) return table[i].fn;
    return NULL;
}

/* --------------------------------------------------------------------- EGL */
static void *egl_lib;

static void *host_egl(const char *name) {
    if (!egl_lib) {
        egl_lib = dlopen("libEGL.so.1", RTLD_NOW | RTLD_GLOBAL);
        if (!egl_lib) egl_lib = dlopen("libEGL.so", RTLD_NOW | RTLD_GLOBAL);
    }
    return egl_lib ? dlsym(egl_lib, name) : NULL;
}

void *lac_egl_symbol(const char *name) {
    void *fn = host_egl(name);
    if (fn) return fn;
    return NULL;
}

/* -------------------------------------------------------------- mediandk */
/* Media is not implemented. A stub returns a failure instead of pretending,
   so the engine can fall back or report a missing feature. */
static void *ndk_null(void) { return NULL; }
static int ndk_error(void) { errno = ENOSYS; return -1; }
static long ndk_long(void) { return 0; }

void *lac_mediandk_symbol(const char *name) {
    (void)name;
    /* All media and window symbols answer with a failing stub. */
    (void)ndk_null; (void)ndk_error; (void)ndk_long;
    return (void *)ndk_error;
}

void lac_print_prefix(void) {
    const char *const keys[] = {"ANDROID_DATA", "EXTERNAL_STORAGE", "HOME", "TMPDIR"};
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); i++) {
        const char *value = getenv(keys[i]);
        printf("  %-16s %s\n", keys[i], value ? value : "(unset)");
    }
    printf("  %-16s %s\n", "APK", g_apk[0] ? g_apk : "(none)");
    printf("  %-16s %d\n", "assets", g_entry_count);
}
