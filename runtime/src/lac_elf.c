#include "lac.h"

#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static int already_loaded(const lac_world *w, const char *name) {
    for (int i = 0; i < w->count; i++)
        if (strcmp(w->libs[i].name, name) == 0) return i;
    return -1;
}

static int map_library(const char *path, lac_lib *lib, char *err, size_t errlen) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        snprintf(err, errlen, "open %s: %s", path, strerror(errno));
        return -1;
    }
    struct stat st;
    if (fstat(fd, &st) < 0) {
        snprintf(err, errlen, "stat %s: %s", path, strerror(errno));
        close(fd);
        return -1;
    }
    void *file = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (file == MAP_FAILED) {
        snprintf(err, errlen, "mmap %s: %s", path, strerror(errno));
        close(fd);
        return -1;
    }
    const Elf64_Ehdr *eh = file;
    if (memcmp(eh->e_ident, ELFMAG, SELFMAG) != 0 || eh->e_ident[EI_CLASS] != ELFCLASS64) {
        snprintf(err, errlen, "%s is not a 64-bit ELF", path);
        munmap(file, (size_t)st.st_size);
        close(fd);
        return -1;
    }
    if (eh->e_machine != EM_AARCH64) {
        snprintf(err, errlen, "%s is not AArch64 (machine %u)", path, eh->e_machine);
        munmap(file, (size_t)st.st_size);
        close(fd);
        return -1;
    }

    const Elf64_Phdr *ph = (const Elf64_Phdr *)((const char *)file + eh->e_phoff);
    uint64_t low = UINT64_MAX, high = 0;
    for (int i = 0; i < eh->e_phnum; i++) {
        if (ph[i].p_type != PT_LOAD) continue;
        if (ph[i].p_vaddr < low) low = ph[i].p_vaddr;
        uint64_t end = ph[i].p_vaddr + ph[i].p_memsz;
        if (end > high) high = end;
    }
    if (low == UINT64_MAX) {
        snprintf(err, errlen, "%s has no loadable segments", path);
        munmap(file, (size_t)st.st_size);
        close(fd);
        return -1;
    }
    size_t span = (size_t)(high - low);
    void *base = mmap(NULL, span, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (base == MAP_FAILED) {
        snprintf(err, errlen, "reserve %zu bytes: %s", span, strerror(errno));
        munmap(file, (size_t)st.st_size);
        close(fd);
        return -1;
    }

    for (int i = 0; i < eh->e_phnum; i++) {
        if (ph[i].p_type != PT_LOAD) continue;
        char *dst = (char *)base + (ph[i].p_vaddr - low);
        if (ph[i].p_filesz) memcpy(dst, (const char *)file + ph[i].p_offset, ph[i].p_filesz);
        if (ph[i].p_memsz > ph[i].p_filesz)
            memset(dst + ph[i].p_filesz, 0, ph[i].p_memsz - ph[i].p_filesz);
        size_t page = (size_t)sysconf(_SC_PAGESIZE);
        uintptr_t start = (uintptr_t)dst & ~(page - 1);
        size_t len = (size_t)(dst + ph[i].p_memsz - (char *)start);
        int prot = PROT_READ;
        if (ph[i].p_flags & PF_W) prot |= PROT_WRITE;
        if (ph[i].p_flags & PF_X) prot |= PROT_EXEC;
        mprotect((void *)start, len, prot);
    }

    lib->base = base;
    lib->span = span;
    lib->name[0] = '\0';
    lib->symtab = NULL;
    lib->symcount = 0;
    lib->strtab = NULL;
    lib->dynamic = NULL;
    lib->dyncount = 0;
    lib->init_array = NULL;
    lib->init_count = 0;

    const char *soname = NULL;
    for (int i = 0; i < eh->e_phnum; i++) {
        if (ph[i].p_type != PT_DYNAMIC) continue;
        const Elf64_Dyn *dyn = (const Elf64_Dyn *)((const char *)base + (ph[i].p_vaddr - low));
        size_t n = ph[i].p_memsz / sizeof(Elf64_Dyn);
        lib->dynamic = dyn;
        lib->dyncount = n;
        for (size_t d = 0; d < n && dyn[d].d_tag != DT_NULL; d++) {
            switch (dyn[d].d_tag) {
            case DT_STRTAB: lib->strtab = (const char *)((char *)base + dyn[d].d_un.d_ptr); break;
            case DT_SYMTAB: lib->symtab = (const Elf64_Sym *)((char *)base + dyn[d].d_un.d_ptr); break;
            case DT_SYMENT: if (dyn[d].d_un.d_val) lib->symcount = 0; break;
            case DT_INIT_ARRAY: lib->init_array = (const uint8_t *)((char *)base + dyn[d].d_un.d_ptr); break;
            case DT_INIT_ARRAYSZ: lib->init_count = dyn[d].d_un.d_val / sizeof(void *); break;
            case DT_SONAME: soname = lib->strtab ? lib->strtab + dyn[d].d_un.d_val : NULL; break;
            default: break;
            }
        }
    }
    if (soname) snprintf(lib->name, sizeof(lib->name), "%s", soname);
    else {
        const char *slash = strrchr(path, '/');
        snprintf(lib->name, sizeof(lib->name), "%s", slash ? slash + 1 : path);
    }
    /* The symbol and string table sizes come from the section headers. The
       distance between the two tables is not a safe guess. */
    lib->strsize = 0;
    if (eh->e_shoff && eh->e_shnum) {
        const Elf64_Shdr *sh = (const Elf64_Shdr *)((const char *)file + eh->e_shoff);
        for (int i = 0; i < eh->e_shnum; i++) {
            if (sh[i].sh_type != SHT_DYNSYM || !sh[i].sh_entsize) continue;
            lib->symcount = sh[i].sh_size / sh[i].sh_entsize;
            if (sh[i].sh_link < eh->e_shnum) lib->strsize = sh[sh[i].sh_link].sh_size;
            break;
        }
    }
    if (!lib->symcount && lib->symtab && lib->strtab) {
        ptrdiff_t bytes = (const char *)lib->strtab - (const char *)lib->symtab;
        if (bytes > 0) lib->symcount = (size_t)bytes / sizeof(Elf64_Sym);
    }
    munmap(file, (size_t)st.st_size);
    close(fd);
    return 0;
}

void *lac_find_symbol(lac_world *w, const char *name) {
    for (int i = 0; i < w->count; i++) {
        lac_lib *lib = &w->libs[i];
        if (!lib->symtab || !lib->strtab) continue;
        for (size_t s = 1; s < lib->symcount; s++) {
            const Elf64_Sym *sym = &lib->symtab[s];
            if (sym->st_shndx == SHN_UNDEF || !sym->st_value) continue;
            if (lib->strsize && sym->st_name >= lib->strsize) continue;
            const char *symname = lib->strtab + sym->st_name;
            if (strcmp(symname, name) == 0)
                return (char *)lib->base + sym->st_value;
        }
    }
    return NULL;
}

static int load_one(lac_world *w, const char *libdir, const char *name, FILE *log) {
    if (already_loaded(w, name) >= 0) return 0;
    if (w->count >= LAC_MAX_LIBS) return -1;
    char path[1024];
    snprintf(path, sizeof(path), "%s/%s", libdir, name);
    char err[256];
    lac_lib *lib = &w->libs[w->count];
    if (map_library(path, lib, err, sizeof(err)) < 0) {
        if (log) fprintf(log, "  skip %s: %s\n", name, err);
        return -1;
    }
    w->count++;
    if (log) fprintf(log, "  mapped %-24s %zu bytes\n", lib->name, lib->span);

    if (lib->dynamic && lib->strtab) {
        for (size_t d = 0; d < lib->dyncount && lib->dynamic[d].d_tag != DT_NULL; d++) {
            if (lib->dynamic[d].d_tag != DT_NEEDED) continue;
            const char *needed = lib->strtab + lib->dynamic[d].d_un.d_val;
            if (lac_shim_owns_library(needed)) continue;
            if (strncmp(needed, "lib", 3) != 0) continue;
            load_one(w, libdir, needed, log);
        }
    }
    return 0;
}

int lac_world_load(lac_world *w, const char *libdir, const char *const *names, int nnames) {
    memset(w, 0, sizeof(*w));
    snprintf(w->emptydir, sizeof(w->emptydir), "%s", libdir);
    for (int i = 0; i < nnames; i++) load_one(w, libdir, names[i], stdout);
    return w->count;
}

int lac_apply_relocs(lac_world *w, lac_lib *lib, lac_resolve_fn resolve, void *ctx,
                     lac_reloc_stats *stats, FILE *log) {
    memset(stats, 0, sizeof(*stats));
    if (!lib->dynamic || !lib->strtab) return -1;
    const Elf64_Rela *rela = NULL;
    size_t rela_count = 0;
    const Elf64_Rela *jmprel = NULL;
    size_t jmprel_count = 0;
    const Elf64_Sym *symtab = lib->symtab;

    for (size_t d = 0; d < lib->dyncount && lib->dynamic[d].d_tag != DT_NULL; d++) {
        switch (lib->dynamic[d].d_tag) {
        case DT_RELA: rela = (const Elf64_Rela *)((char *)lib->base + lib->dynamic[d].d_un.d_ptr); break;
        case DT_RELASZ: rela_count = lib->dynamic[d].d_un.d_val / sizeof(Elf64_Rela); break;
        case DT_JMPREL: jmprel = (const Elf64_Rela *)((char *)lib->base + lib->dynamic[d].d_un.d_ptr); break;
        case DT_PLTRELSZ: jmprel_count = lib->dynamic[d].d_un.d_val / sizeof(Elf64_Rela); break;
        case DT_SYMTAB: symtab = (const Elf64_Sym *)((char *)lib->base + lib->dynamic[d].d_un.d_ptr); break;
        default: break;
        }
    }
    if (!symtab) return 0;

    /* The PLT table lives apart from RELA on some builds, and both must be
       applied. Pass 0 handles RELA, pass 1 handles JMPREL. */
    for (int pass = 0; pass < 2; pass++) {
    const Elf64_Rela *table = pass == 0 ? rela : jmprel;
    size_t count = pass == 0 ? rela_count : jmprel_count;
    if (!table || !count) continue;

    for (size_t i = 0; i < count; i++) {
        const Elf64_Rela *r = &table[i];
        unsigned type = ELF64_R_TYPE(r->r_info);
        unsigned symidx = (unsigned)ELF64_R_SYM(r->r_info);
        uint64_t *where = (uint64_t *)((char *)lib->base + r->r_offset);
        switch (type) {
        case R_AARCH64_RELATIVE:
            *where = (uint64_t)lib->base + r->r_addend;
            stats->relative++;
            break;
        case R_AARCH64_JUMP_SLOT:
        case R_AARCH64_GLOB_DAT:
        case R_AARCH64_ABS64: {
            const char *name = NULL;
            if (symidx && lib->strtab && (!lib->symcount || symidx < lib->symcount)
                && (!lib->strsize || symtab[symidx].st_name < lib->strsize))
                name = lib->strtab + symtab[symidx].st_name;
            if (!name || !*name) { stats->unresolved++; break; }
            void *addr = lac_find_symbol(w, name);
            if (!addr && resolve) addr = resolve(lib->name, name, ctx);
            if (!addr) {
                stats->unresolved++;
                if (log) fprintf(log, "  unresolved %s in %s\n", name, lib->name);
                break;
            }
            *where = (uint64_t)addr + (type == R_AARCH64_ABS64 ? (uint64_t)r->r_addend : 0);
            if (type == R_AARCH64_JUMP_SLOT) stats->jump_slot++;
            else if (type == R_AARCH64_GLOB_DAT) stats->glob_dat++;
            else stats->other++;
            break;
        }
        default:
            stats->other++;
            break;
        }
    }
    }
    return 0;
}

void lac_print_stats(const char *name, const lac_reloc_stats *st) {
    printf("  %-22s relative=%lu jump=%lu glob=%lu other=%lu unresolved=%lu\n",
           name, st->relative, st->jump_slot, st->glob_dat, st->other, st->unresolved);
}
