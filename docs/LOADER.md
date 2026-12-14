# Native route

The game ships AArch64 code only. On an ARM64 Linux machine there is no need
for Waydroid or a translator: the libraries can be mapped and started
directly. `runtime/` holds the start of that loader. On x86-64 it still maps
and relocates the same files, so it doubles as an inspection tool.

## Build

```sh
make -C runtime
sudo make -C runtime install   # optional, copies /usr/bin/lac-runtime
```

Needs `gcc`, `zlib1g-dev`, and `dlopen` (glibc).

## Run

```sh
lac-runtime \
  --apk   ~/.local/share/lac-linux/games/com.MA.LAC/files/com.MA.LAC.apk \
  --libdir ~/.local/share/lac-linux/games/com.MA.LAC/libs/arm64-v8a \
  --load  libmain.so,libunity.so,libil2cpp.so
```

The app has the same step behind its own code: Extract writes the APKs and
OBB, and the native backend unpacks the `.so` files from the base APK into
`libs/<abi>/`.

## What works

- ELF64/AArch64 reader: program headers, `PT_LOAD` mapping at the correct
  alignment, zero-filled bss, per-segment protections.
- Dynamic section: `DT_NEEDED` walk (skipping libraries the shims answer),
  `DT_SONAME`, `DT_SYMTAB`, `DT_STRTAB`, `DT_INIT_ARRAY`, plus the `.rela.dyn`
  and `.rela.plt` tables. Relocations: `R_AARCH64_RELATIVE`, `JUMP_SLOT`,
  `GLOB_DAT`, `ABS64`.
- Symbol lookup across every mapped library, then the shim table.
- A zip reader over the APK so `AAssetManager_open` returns the real bytes
  of `assets/bin/Data/data.unity3d`.
- `liblog` printing, `__system_property_get`, `__errno`, `__FD_SET_chk`,
  `__gnu_strerror_r`, `dlopen`/`dlsym` redirection, and host `libm`,
  `libc++`, `librt` loaded globally.
- `egl*` calls forwarded to the host's `libEGL.so.1`.
- `JNI_OnLoad` and `il2cpp_init` located by symbol; `--jni` calls
  `JNI_OnLoad` on an ARM64 host with a minimal `JavaVM` whose calls answer
  "not supported".

## Measured on this machine

x86-64 host, libraries from `com.MA.LAC` version 65:

| library | relocations applied | unresolved |
| --- | --- | --- |
| libmain.so | 9 relative, 12 jump slot | 0 |
| libunity.so | 53 428 relative, 600 jump, 69 glob, 181 other | 3 |
| libil2cpp.so | 302 254 relative, 592 jump, 164 glob, 1 813 other | 1 |

The two names left are `__sF` (bionic's stdio array) and one C++ thread
safe static guard inside libunity.

`assets/bin/Data/data.unity3d` and `global-metadata.dat` are read from the
APK in the same run.

## What is missing

- Execution. The instructions are AArch64. On x86-64 the file is mapped but
  not run; use bifrost-emu there. On ARM64 the loader can call the entry
  points, but a real `JavaVM` and Android framework objects are still needed
  before Unity accepts `JNI_OnLoad`.
- `libmediandk`: every call answers `ENOSYS`. Video playback has no path yet.
- `ANativeWindow_*`, `AInputQueue_*` and `AImage*` answer with a failure stub;
  `ALooper_*`, `AChoreographer_*`, `AHardwareBuffer_*` and `ASensor*` are
  implemented in `lac_ndk.c` (the frame callback runs its own 60 Hz thread).
- The Unity asset manager expects a Java object; this build hands the engine
  a C asset reader instead, so a Java shim layer is the next step.
