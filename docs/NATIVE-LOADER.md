# Native loader plan

Goal: start `libmain.so` from the APK on Linux, with no Android system and no
container. The game keeps its own Unity engine; we supply what Android would.

## What `lac_linux.elfreport` finds

| Library | Exports | Imports | Needs |
| --- | --- | --- | --- |
| `libmain.so` | 1 (`JNI_OnLoad`) | 12 | libc, libm, libdl, liblog |
| `libunity.so` | 522 | ~40 | libc, libm, libdl, liblog, libandroid, libEGL, libmediandk, libz |
| `libil2cpp.so` | 2416 | ~40 | libc, libm, libdl, liblog |

The imports are ordinary libc calls with an Android flavour: `__cxa_finalize`,
`__cxa_atexit`, `__register_atfork`, `pthread_*`, `dlsym`, `dlopen`. glibc
answers almost all of them. `__register_atfork` needs a small wrapper.

So the shim surface is four libraries:

- `liblog.so` — `__android_log_print` and friends. Write to stderr and to a log
  file in the game's prefix.
- `libandroid.so` — `ANativeWindow_*`, `AAssetManager_*`,
  `AStorageManager_*`, `AInputQueue_*`. The heavy one. Asset manager reads
  `assets/` from the APK, storage manager reads the OBB.
- `libEGL.so` — `eglGetDisplay`, `eglCreateWindowSurface`, `eglMakeCurrent`,
  `eglSwapBuffers`. Map onto a Wayland surface (or X11) plus the host EGL.
- `libmediandk.so` — `AMediaExtractor_*`, `AMediaCodec_*`. Only for video
  playback; stubs that fail are acceptable at first.

## Steps

1. **Prefix.** `storage.ensure()` builds the Android tree and `map_path()`
   resolves a game path. The loader installs an interposer for `open`, `openat`,
   `stat`, `access`, `mkdir` and `rename`. Any path under `/data/`,
   `/storage/` or `/sdcard` goes through `map_path()`.
2. **Load.** Read the ELF header of each `.so`, map the `PT_LOAD` segments with
   the Android page size (16 KB), apply `R_AARCH64_RELATIVE`, and resolve each
   `R_AARCH64_JUMP_SLOT`/`GLOB_DAT` from: already loaded Android libs, the host
   libc set, or a shim table. A missing symbol must fail loudly.
3. **Start.** Call `JNI_OnLoad(vm, nullptr)` from `libmain.so`, then the libil2cpp
   entry point (`il2cpp_init`). il2cpp needs a `JavaVM`; a small JNI layer
   answers the platform calls (`android.os.Build`, `Activity`, `Context`).
4. **Window.** Unity asks `libandroid` for the `ANativeWindow` and `libEGL` for
   the surface. Give it a Wayland `wl_egl_window` at the size of the app window.
5. **Input.** Read the bindings from `game.json`, capture the pointer, and turn
   `wl_pointer` motion into `AInputEvent` motion events, keys into key events.
   On foot, car and helicopter use different bindings; the game decides the
   context, so all groups are active at once and only the game reacts to the
   ones that match.
6. **ARM.** On an ARM64 host this all works directly. On x86-64, step 2 maps
   AArch64 code the CPU cannot run. Options: box64 as the process host, with
   our linker living inside it, or a 32-bit/64-bit translator behind the same
   shim table. That is the last step, and the slowest.

## What is already in the repo

- `src/lac_linux/storage.py` — prefix layout, OBB placement, path map
- `src/lac_linux/elfreport.py` — import and shim report
- `src/lac_linux/runtime.py` — backend choice and honest reasons
- `src/lac_linux/inputmap.py` — bindings for foot, car and helicopter
