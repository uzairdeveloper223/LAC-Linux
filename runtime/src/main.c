#include "lac.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/utsname.h>

static void usage(void) {
    printf("lac-runtime - load an Android arm64 game's libraries on Linux\n\n"
           "  --apk PATH         APK or XAPK to read assets from\n"
           "  --libdir DIR       directory with the arm64-v8a libraries\n"
           "  --load LIST        comma separated libraries (default libmain.so)\n"
           "  --data DIR         Android data prefix (default: from environment)\n"
           "  --jni              call JNI_OnLoad on an ARM64 host\n"
           "  --list-shims       print the shim symbols and exit\n"
           "  -h, --help         this text\n");
}

static void *resolve_symbol(const char *lib, const char *sym, void *ctx) {
    (void)lib;
    (void)ctx;
    return lac_shim_lookup(sym);
}

/* A very small JavaVM so JNI_OnLoad has an object to look at. Every call
   answers "not supported", which the engine can see and report. */
typedef struct lac_java_vm lac_java_vm;
typedef struct {
    int (*destroy)(lac_java_vm *);
    int (*attach)(lac_java_vm *, void **, void *, int);
    int (*detach)(lac_java_vm *);
    int (*get_env)(lac_java_vm *, void **, int);
    int (*attach_daemon)(lac_java_vm *, void **, void *, int);
    int (*get_version)(lac_java_vm *);
} lac_vm_iface;
struct lac_java_vm { const lac_vm_iface *functions; };

static int vm_destroy(lac_java_vm *vm) { (void)vm; return 0; }
static int vm_attach(lac_java_vm *vm, void **env, void *args, int mode) {
    (void)vm; (void)args; (void)mode;
    if (env) *env = NULL;
    return -1;
}
static int vm_detach(lac_java_vm *vm) { (void)vm; return -1; }
static int vm_get_env(lac_java_vm *vm, void **env, int version) {
    (void)vm; (void)version;
    if (env) *env = NULL;
    return -1;
}
static int vm_get_version(lac_java_vm *vm) { (void)vm; return 0x00010006; }

int main(int argc, char **argv) {
    const char *apk = NULL, *libdir = NULL, *load = "libmain.so", *data = NULL;
    int call_jni = 0;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--apk") && i + 1 < argc) apk = argv[++i];
        else if (!strcmp(argv[i], "--libdir") && i + 1 < argc) libdir = argv[++i];
        else if (!strcmp(argv[i], "--load") && i + 1 < argc) load = argv[++i];
        else if (!strcmp(argv[i], "--data") && i + 1 < argc) data = argv[++i];
        else if (!strcmp(argv[i], "--jni")) call_jni = 1;
        else if (!strcmp(argv[i], "--list-shims")) {
            for (int s = 0; s < lac_shim_count(); s++) printf("%s\n", lac_shim_name(s));
            return 0;
        } else if (!strcmp(argv[i], "-h") || !strcmp(argv[i], "--help")) { usage(); return 0; }
        else { fprintf(stderr, "unknown option: %s\n", argv[i]); usage(); return 2; }
    }

    lac_shim_init();
    struct utsname uts;
    uname(&uts);
    printf("lac-runtime 0.2.0  host %s\n", uts.machine);

    if (data) {
        setenv("ANDROID_DATA", data, 1);
        setenv("HOME", data, 1);
    }
    if (apk) {
        lac_shim_set_apk(apk);
        printf("assets in %s\n", apk);
        long size = lac_asset_size("assets/bin/Data/data.unity3d");
        printf("  data.unity3d     %ld bytes\n", size);
        printf("  global-metadata  %ld bytes\n",
               lac_asset_size("assets/bin/Data/Managed/Metadata/global-metadata.dat"));
        printf("  AndroidManifest  %ld bytes\n", lac_asset_size("AndroidManifest.xml"));
    }
    if (!libdir) {
        fprintf(stderr, "--libdir is required\n");
        return 2;
    }

    /* Split the load list. */
    char list[1024];
    snprintf(list, sizeof(list), "%s", load);
    const char *names[16];
    int nnames = 0;
    for (char *tok = strtok(list, ","); tok && nnames < 16; tok = strtok(NULL, ","))
        names[nnames++] = tok;

    lac_world world;
    printf("\nloading:\n");
    int loaded = lac_world_load(&world, libdir, names, nnames);
    printf("  %d libraries mapped\n", loaded);

    unsigned long unresolved_total = 0;
    printf("\nrelocating:\n");
    for (int i = 0; i < world.count; i++) {
        lac_reloc_stats stats;
        lac_apply_relocs(&world, &world.libs[i], resolve_symbol, NULL, &stats, stdout);
        lac_print_stats(world.libs[i].name, &stats);
        unresolved_total += stats.unresolved;
    }

    void *jni = lac_find_symbol(&world, "JNI_OnLoad");
    void *il2cpp = lac_find_symbol(&world, "il2cpp_init");
    printf("\nentry points:\n");
    printf("  JNI_OnLoad       %p\n", jni);
    printf("  il2cpp_init      %p\n", il2cpp);
    printf("  unresolved       %lu\n", unresolved_total);

    int arm = !strcmp(uts.machine, "aarch64") || !strcmp(uts.machine, "arm64");
    if (!arm) {
        printf("\nThis host is %s. The libraries are mapped and relocated, but their\n"
               "code is AArch64 and cannot run here. Use bifrost-emu, or run this\n"
               "runtime on an ARM64 machine.\n", uts.machine);
        return 0;
    }
    if (!call_jni || !jni) {
        printf("\nARM64 host. Pass --jni to call JNI_OnLoad.\n");
        return 0;
    }
    lac_vm_iface iface = {vm_destroy, vm_attach, vm_detach, vm_get_env, vm_attach, vm_get_version};
    lac_java_vm vm = {&iface};
    int version = 0;
    int (*onload)(lac_java_vm *, void *) = (int (*)(lac_java_vm *, void *))jni;
    printf("\ncalling JNI_OnLoad...\n");
    fflush(stdout);
    int result = onload(&vm, &version);
    printf("JNI_OnLoad returned 0x%x, version 0x%x\n", result, version);
    return 0;
}
