#include "lac.h"

#include <dlfcn.h>
#include <errno.h>
#include <stdarg.h>
#include <stdlib.h>
#include <sys/select.h>
#include <string.h>
#include <unistd.h>

/* liblog */
static FILE *g_log;
static char g_logpath[512];

void lac_shim_set_log(const char *path) {
    snprintf(g_logpath, sizeof(g_logpath), "%s", path ? path : "");
    if (g_log) { fclose(g_log); g_log = NULL; }
}

static FILE *log_file(void) {
    if (g_log) return g_log;
    if (g_logpath[0]) {
        char archive[600];
        g_log = fopen(g_logpath, "a");
        (void)archive;
    }
    return g_log ? g_log : stderr;
}

int __android_log_print(int prio, const char *tag, const char *fmt, ...) {
    (void)prio;
    va_list ap;
    va_start(ap, fmt);
    FILE *out = log_file();
    fprintf(out, "[%s] ", tag ? tag : "lac");
    vfprintf(out, fmt, ap);
    fputc('\n', out);
    fflush(out);
    va_end(ap);
    return 0;
}

int __android_log_write(int prio, const char *tag, const char *text) {
    return __android_log_print(prio, tag, "%s", text);
}

int __android_log_vprint(int prio, const char *tag, const char *fmt, va_list ap) {
    (void)prio;
    FILE *out = log_file();
    fprintf(out, "[%s] ", tag ? tag : "lac");
    vfprintf(out, fmt, ap);
    fputc('\n', out);
    fflush(out);
    return 0;
}

/* Bionic details glibc does not export under the same contract. */
static int lac_register_atfork(void *prepare, void *parent, void *child, void *dso) {
    (void)prepare; (void)parent; (void)child; (void)dso;
    return 0;
}

static int lac_device_api_level(void) { return 35; }

static int lac_system_property_get(const char *name, char *value) {
    (void)name;
    if (value) value[0] = '\0';
    return 0;
}

static int *lac_errno_location(void) { return &errno; }

static void lac_fd_set_chk(int fd, void *set, size_t size) {
    (void)size;
    if (set) FD_SET(fd, (fd_set *)set);
}

static int lac_gnu_strerror_r(int err, char *buf, size_t len) {
    return strerror_r(err, buf, len);
}

/* Load the host libraries that answer the rest of the imports. */
void lac_shim_init(void) {
    static const char *const libs[] = {
        "libm.so.6", "libstdc++.so.6", "librt.so.1", "libpthread.so.0", "libgcc_s.so.1",
    };
    for (size_t i = 0; i < sizeof(libs) / sizeof(libs[0]); i++)
        dlopen(libs[i], RTLD_NOW | RTLD_GLOBAL);
}

static void *lac_dlopen(const char *name, int flag) {
    (void)flag;
    if (!name) return NULL;
    if (lac_shim_owns_library(name)) return (void *)0x1; /* a shim answers it */
    char soname[256];
    snprintf(soname, sizeof(soname), "%s", name);
    void *handle = dlopen(soname, RTLD_NOW | RTLD_GLOBAL);
    if (!handle) handle = dlopen(name, RTLD_NOW | RTLD_GLOBAL);
    return handle;
}

static void *lac_dlsym(void *handle, const char *name) {
    if (!name) return NULL;
    if (handle == (void *)0x1 || handle == NULL) {
        void *addr = lac_shim_lookup(name);
        if (addr) return addr;
        return dlsym(RTLD_DEFAULT, name);
    }
    return dlsym(handle, name);
}

static const char *lac_dlerror(void) { return dlerror(); }
static int lac_dlclose(void *handle) { if (handle && handle != (void *)0x1) return dlclose(handle); return 0; }

typedef struct { const char *name; void *fn; } shim_entry;

/* Implemented in lac_android.c */
void *lac_egl_symbol(const char *name);
void *lac_ndk_symbol(const char *name);
void *lac_asset_open(const char *name, long *length);
void *lac_mediandk_symbol(const char *name);

static const shim_entry g_shims[] = {
    {"__android_log_print", (void *)__android_log_print},
    {"__android_log_write", (void *)__android_log_write},
    {"__android_log_vprint", (void *)__android_log_vprint},
    {"__android_log_assert", (void *)__android_log_write},
    {"__register_atfork", (void *)lac_register_atfork},
    {"android_get_device_api_level", (void *)lac_device_api_level},
    {"__system_property_get", (void *)lac_system_property_get},
    {"dlopen", (void *)lac_dlopen},
    {"dlsym", (void *)lac_dlsym},
    {"dlclose", (void *)lac_dlclose},
    {"dlerror", (void *)lac_dlerror},
    {"__errno", (void *)lac_errno_location},
    {"__errno_location", (void *)lac_errno_location},
    {"__FD_SET_chk", (void *)lac_fd_set_chk},
    {"__gnu_strerror_r", (void *)lac_gnu_strerror_r},
};

int lac_shim_count(void) { return (int)(sizeof(g_shims) / sizeof(g_shims[0])); }
const char *lac_shim_name(int index) {
    if (index < 0 || index >= lac_shim_count()) return "";
    return g_shims[index].name;
}

/* Libraries this runtime answers itself instead of opening from disk. */
static const char *const g_owned[] = {
    "libc.so", "libm.so", "libdl.so", "liblog.so", "libandroid.so", "libEGL.so",
    "libGLESv1_CM.so", "libGLESv2.so", "libmediandk.so", "libz.so",
    "libOpenSLES.so", "libaaudio.so", "libvulkan.so", "libstdc++.so",
    "libnativewindow.so", "libsync.so", "libjnigraphics.so",
};

int lac_shim_owns_library(const char *soname) {
    for (size_t i = 0; i < sizeof(g_owned) / sizeof(g_owned[0]); i++)
        if (strcmp(g_owned[i], soname) == 0) return 1;
    return 0;
}

void *lac_host_symbol(const char *name) {
    return dlsym(RTLD_DEFAULT, name);
}

void *lac_shim_lookup(const char *name) {
    for (size_t i = 0; i < sizeof(g_shims) / sizeof(g_shims[0]); i++)
        if (strcmp(g_shims[i].name, name) == 0) return g_shims[i].fn;

    /* AAssetManager_* */
    if (strncmp(name, "AAssetManager_", 14) == 0 || strcmp(name, "AAssetManager_fromJava") == 0)
        return lac_asset_open(name, NULL);
    if (strncmp(name, "AAsset", 6) == 0) return lac_asset_open(name, NULL);

    if (strncmp(name, "egl", 3) == 0) return lac_egl_symbol(name);
    if (strncmp(name, "gl", 2) == 0) return lac_host_symbol(name);
    if (strcmp(name, "__sF") == 0) return NULL;
    if (strncmp(name, "AMedia", 6) == 0 || strncmp(name, "AImage", 6) == 0)
        return lac_mediandk_symbol(name);
    if (strncmp(name, "ANativeWindow", 13) == 0) return lac_mediandk_symbol(name);
    if (strncmp(name, "ALooper", 7) == 0 || strncmp(name, "AChoreographer", 14) == 0
        || strncmp(name, "AHardwareBuffer", 15) == 0 || strncmp(name, "ASensor", 7) == 0
        || strncmp(name, "AMEDIAFORMAT_KEY", 16) == 0) {
        void *ndk = lac_ndk_symbol(name);
        if (ndk) return ndk;
    }
    if (!strcmp(name, "__android_log_buf_write") || !strcmp(name, "android_set_abort_message")
        || !strcmp(name, "__assert2") || !strcmp(name, "__FD_ISSET_chk")
        || !strcmp(name, "__system_property_find") || !strcmp(name, "__system_property_read")) {
        void *ndk = lac_ndk_symbol(name);
        if (ndk) return ndk;
    }

    void *host = lac_host_symbol(name);
    if (host) return host;
    return NULL;
}
