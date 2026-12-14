/* LAC native runtime: load Android arm64 libraries on Linux. */
#ifndef LAC_H
#define LAC_H

#include <elf.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#define LAC_MAX_LIBS 32
#define LAC_MAX_NAME 128

typedef struct {
    char name[LAC_MAX_NAME];
    void *base;
    size_t span;
    const Elf64_Sym *symtab;
    size_t symcount;
    const char *strtab;
    size_t strsize;
    const Elf64_Dyn *dynamic;
    size_t dyncount;
    const uint8_t *init_array;
    size_t init_count;
    int from_apk;
} lac_lib;

typedef struct {
    unsigned long relative;
    unsigned long jump_slot;
    unsigned long glob_dat;
    unsigned long other;
    unsigned long unresolved;
} lac_reloc_stats;

typedef void *(*lac_resolve_fn)(const char *lib, const char *sym, void *ctx);

typedef struct {
    lac_lib libs[LAC_MAX_LIBS];
    int count;
    char emptydir[512];
} lac_world;

int lac_world_load(lac_world *w, const char *libdir, const char *const *names, int nnames);

void *lac_find_symbol(lac_world *w, const char *name);

int lac_apply_relocs(lac_world *w, lac_lib *lib, lac_resolve_fn resolve, void *ctx,
                     lac_reloc_stats *stats, FILE *log);

void lac_print_stats(const char *name, const lac_reloc_stats *st);

/* Shims */
void *lac_shim_lookup(const char *name);
int lac_shim_count(void);
const char *lac_shim_name(int index);
void *lac_host_symbol(const char *name);
int lac_shim_owns_library(const char *soname);
void lac_shim_set_apk(const char *apk_path);
void lac_shim_set_log(const char *path);
void lac_shim_init(void);

/* Assets (zip inside the APK) */
int lac_asset_exists(const char *path);
long lac_asset_read(const char *path, void **data);
long lac_asset_size(const char *path);

/* Android storage prefix from the environment */
void lac_print_prefix(void);

#endif
