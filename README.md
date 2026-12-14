# LAC Linux

An open-source GTK4 client for **Los Angeles Crimes** on Linux.

The app keeps your games in a library, shows what each build contains, maps
keyboard and mouse controls, and gives the game Android-shaped storage so saves
and the OBB have a home.

Every part of the pipeline is here and runs: import, storage, input mapping,
ELF inspection and asset extraction. The native game loader is the one piece
still missing, and the reason is below.

![Library and game page](docs/screenshot-library.png)

![Los Angeles Crimes running through bifrost-emu on Linux](docs/screenshot-ingame.png)

## What the game is

Read from `assets/Los-Angeles-Crimes-2.0.1.xapk` (package `com.MA.LAC`, version
2.0.1, version code 65):

| Item | Value |
| --- | --- |
| Engine | Unity 6000.3.18f1, IL2CPP scripting |
| Native code | `arm64-v8a` and `armeabi-v7a` only |
| Libraries | `libmain.so`, `libunity.so` (28 MB), `libil2cpp.so` (50 MB), plus ad SDKs |
| Dynamic deps | `libc`, `libm`, `libdl`, `liblog`, `libandroid`, `libEGL`, `libmediandk`, `libz` |
| Payload | 400 MB OBB with a 346 MB `data.unity3d` bundle |
| Min / target SDK | 25 / 36 |

`libmain.so` and `libil2cpp.so` want only bionic `libc`, `libm`, `libdl` and
`liblog`. `libunity.so` wants the Android platform: `libandroid`, `libEGL` and
`libmediandk`. That is a small, known shim surface.

## Why the native route is stuck on x86-64

Cordial can map Roblox's `libroblox.so` because Roblox ships an **x86-64**
Android build. This game ships **ARM only**. On an x86-64 desktop there is no
matching machine code to map, so a loader alone cannot start it. The app says
this in the Runtime section and in the Launch dialog instead of pretending.

Three routes, in order of effort:

1. **Waydroid** — runs the build as it is, with ARM translation inside Android.
   The app detects it and launches with `waydroid app launch com.MA.LAC`.
2. **ARM64 host** — on an ARM64 Linux machine the native route needs only the
   bionic linker and the Android shims. No translator.
3. **x86-64 with a translator** — bionic linker, Android shims and box64 or
   FEX-Emu for the ARM code. Possible, slow, and the most work.

## Running ARM64 on x86-64

The game ships no x86-64 code, so a loader alone cannot start it. Other people
hit this wall too, and there are working answers now:

| Project | What it does | Note |
| --- | --- | --- |
| [bifrost-emu](https://github.com/sloppyman2567/bifrost-emu) | User-mode AArch64 JIT with an Android 15 layer, host GL/Vulkan | Unlicense; `bifrost-emu game.xapk`; 15 of 19 games playable, Roblox not yet |
| [droidloom](https://github.com/denialwm/droidloom) | Android on the Linux kernel in Wayland windows, ARM64 via Teto | newer, no VM |
| [shiraz](https://github.com/spectre-oss/shiraz) | Standalone ART plus host bridges, ARM64 via Digitalis | GPL-3.0, experimental |
| [serein](https://github.com/niizam/serein) | ARM64 to x86-64 native bridge for Android 11 emulators | built on AOSP Berberis |
| [androidrecomp](https://github.com/sp00nznet/androidrecomp) | Lifts ARM64 game code to C, then compiles it for the desktop | per-title work, no emulator |

The app detects a translator and adds it as a backend. With `bifrost-emu` in
`PATH`, **Launch** runs `bifrost-emu <your XAPK>`. Nothing else to set.

```bash
git clone https://github.com/sloppyman2567/bifrost-emu && cd bifrost-emu
make bootstrap
export PATH="$HOME/.local/bin:$PATH"
```

For a fully native build of this game on x86-64, the path is static lifting
(`androidrecomp`) or a translator inside our own loader. Both are large jobs.
The honest answer today: use a translator or Waydroid.

LAC also publishes Linux **server** builds at
[lacrimesonline.com/builds](https://lacrimesonline.com/builds). They are
dedicated servers, not a playable client.

## Install bifrost-emu from the app

Open the game, find the **Runtime** group, and press **Install**. The app
downloads the bifrost-emu installer, checks its pinned size and SHA-256, and
runs it. It shows the installer log and a progress bar. After that the Runtime
row says Ready and **Launch** starts the game.

## Install and run

Needs GTK 4.10+, libadwaita 1.4+, PyGObject.

```bash
./run.sh
```

Press **+** and choose the XAPK. The app reads the manifest, icon, ABIs and
engine, then adds the game.

### Debian package

```bash
./packaging/build-deb.sh
sudo apt install ./build/lac-linux_0.2.0_amd64.deb
```

The package installs `lac-linux` and `lac-assets`. No Flatpak, no Snap.

## Storage

Each game gets an Android-shaped tree under
`~/.local/share/lac-linux/games/<package>/android/`:

```
data/data/<pkg>/{files,cache,databases,shared_prefs,no_backup,code_cache}
data/user/0/<pkg>            -> data/data/<pkg>
storage/emulated/0/Android/data/<pkg>/{files,cache,no_backup}
storage/emulated/0/Android/obb/<pkg>
storage/emulated/0/Android/media/<pkg>
sdcard                       -> storage/emulated/0
```

`storage.py` creates the tree and maps an Android path to the host path with
`map_path()`. The loader will use that map to rewrite `open`, `stat` and
`access` calls from the game.

Extraction and OBB placement are driven by what the XAPK actually holds, not by
this one game:

- **Extract** pulls every APK (base and splits) and every OBB, and skips a file
  that is already there with the same size. It reports how many of each it
  wrote.
- **Place OBB** finds every runtime on the machine that reads this game's OBBs
  and puts each OBB in each one: the LAC Linux prefix, bifrost-emu (both its
  managed and base roots) and Waydroid when present. A runtime is only a
  target when its folder already exists.
- The copy is a hard link when both paths are on the same file system, so a
  400 MB OBB is not copied a second time. Otherwise it falls back to a copy.
- Launch does this automatically before it starts the game.

Set `LAC_DATA_DIR` to move the whole library.

## Input

The game page has one binding group per context: On Foot, Car, Bike,
Helicopter, Camera and Menus. Click a binding, then press a key or a mouse
button. Defaults follow the keys the game's own `InputManager` defines: `WASD`,
`space` jump, `mouse1` fire, `mouse2` aim, `E` interact, `R` reload, `Q` next
weapon, `1` and `2` weapon slots, `Tab` phone, `F` enter or leave a vehicle,
`L` lights, `V` first or third person, `Esc` back, arrows in menus.

Values are stored in `game.json`:

```json
{
  "input": {
    "on_foot": { "move_forward": "W", "fire": "mouse1", "look": "mouse-look" },
    "vehicle": { "steer_left": "A", "throttle": "W", "lights": "L" },
    "bike": { "steer_left": "A", "throttle": "W", "handbrake": "space" },
    "helicopter": { "yaw_left": "A", "throttle_up": "Shift_L" },
    "camera": { "toggle_view": "V", "zoom_in": "mouse3" },
    "menus": { "phone": "Tab", "confirm": "return", "back": "escape" }
  },
  "settings": { "capture_mouse": true, "sensitivity": 1.0, "invert_y": false,
                "resolution": "540" }
}
```

Mouse look, pointer capture and sensitivity are settings, not bindings, because
the game reads the pointer directly.

## Speed on a normal laptop

Measured on this machine: Intel i5-8365U (15 W, 4 cores), Intel UHD 620,
Mesa 26.3.2. The GPU is used (`Mesa Intel(R) UHD Graphics 620`), so the GPU is
not the problem. The frame cost is the ARM64 to x86-64 translation on a 15 W
CPU, plus Google Ads spending main-thread time in a WebView during loading.

What helps, in order:

1. **Close heavy browser tabs.** Brave held about 60% of the CPU during a test.
2. **Performance power profile:** `powerprofilesctl set performance`.
3. **Smaller render size:** the game page has a Display setting. 540 means
   960 x 540 scaled to the window, and costs much less fill than 720.
4. **`gamemoderun`:** the app uses it when it is installed.
5. **Offline start:** `BIFROST_ANDROID_OFFLINE=1` skips the ad WebView load,
   which is most of the black-screen time. Use it for single player.

Loading has two parts. The first run compiles the app and the Android runtime
and takes minutes; later runs take about a second for that part. The rest is the
game starting its engine and asking the ad network for a banner.

bifrost-emu's Wayland path crashes inside `eglInitialize` on this Mesa version.
The X11 path renders. The app sets `SDL_VIDEODRIVER=x11` and `EGL_PLATFORM=x11`
when a display is present for that reason.

## Mouse look and pointer capture

bifrost-emu gives Android a touchscreen: the host mouse becomes a finger, so
the game's own `Mouse X` axis never moves. The game's `InputManager` also has
a full pad layout (`Ps4_RH`, `Ps4_RV`, d-pad, L2, R2 and the buttons), so the
app makes a virtual DualShock 4 with `uinput`:

- mouse motion moves the right stick, scaled by **Look sensitivity (pad)**
- left mouse button is R2 (fire, held while pressed)
- right mouse button toggles L2 (aim on, aim off); the status row shows it
- the pad is ready before the emulator starts, so SDL sees it at start
- the pad carries the controls even when the pointer is free

Only one pad helper runs at a time. A second one would make a second
controller, and Android could pick the one nobody feeds.

The pointer is captured only when the player is really in a world scene. The
game logs `[NetworkManager] Server scene changed: Island` when a world loads,
and the helper follows that log. In a menu, on the phone or in the editor the
pointer stays a normal pointer, so clicks go where you point. See
`docs/INPUT.md` for the log lines and the editor classes.

While captured, the pointer is hidden and confined to the game window. The
helper also takes every XInput2 pointer device away from the other clients,
which is the part that matters: bifrost-emu reads the pointer as relative
XInput2 motion, and raw motion passes a pointer grab. With the devices held,
the emulator sees no motion and no button at all, so the game gets no touch
drags, no stray taps and no weapon wheel from the desktop, and the desktop
gets no clicks. A device grab ends when the helper exits, so a crash cannot
leave the mouse dead.
**F9** or the **middle mouse button** frees it; a **click in the game window**
takes it back. The **Input status** row on the game page shows the mode, the
scene and the capture state.

Your user must be in the `input` group, because `/dev/uinput` is root-owned.
The **Test** button on the game page creates the pad, moves it and reads the
events back from the kernel. On this machine `id -nG` shows `input` and the
test returns `ok`; the window finder and the pointer grab were tested against
a real X11 window. I have not played the game with this build, so the in-game
feel is for you to check.

## Keys and events

The game ships a Unity `InputManager` with 52 axes, so it already takes a
keyboard and a mouse: `WASD`, `space` jump, `mouse1` fire, `mouse2` aim, `E`
interact, `R` reload, `Q` weapon, `Tab` phone, `F` enter/exit. `docs/INPUT.md`
has the full table.

`src/lac_linux/keys.py` maps each binding to its Linux evdev code and its
Android key code. `src/lac_linux/input_events.py` turns bindings into Android
key and motion events, keeps the pointer in surface pixels, and applies mouse
sensitivity and inverted Y. Both have a small CLI or demo:

```bash
PYTHONPATH=src python3 -m lac_linux.keys
PYTHONPATH=src python3 -m lac_linux.input_events
```

## Process status

While a game page is open, the app checks every two seconds whether the game
is running. It reads `/proc` and looks for the package name in the process
arguments, so it catches asgard's Android process as well as the emulator
that hosts it. A zombie is not a running game, and the app never counts
itself.

The Game group shows `Not running`, or `Running · PID · memory · CPU`. When
the game runs, Launch turns into a disabled `Running` button and a Stop
button appears. Stop sends `SIGTERM`, waits eight seconds, then sends
`SIGKILL`. The `Session log` row opens the newest bifrost-emu `stdout.log`
and says when it was last written. The game cards in the library also say
`Running` for a live game.

## Native loader

The `runtime/` folder is a small C loader for the game's AArch64 libraries.
It maps the segments, applies the relocations, resolves imports against
Android shims, reads assets from the APK, and finds `JNI_OnLoad` and
`il2cpp_init`. `docs/LOADER.md` has the commands, the measured numbers and
the list of what is still missing (execution on x86-64, media, and a Java
layer for Unity's asset manager).

On this machine, with the real files, it applies 53 428 relocations to
`libunity.so` and 302 254 to `libil2cpp.so`, leaves 4 imports unresolved
(`__sF` and one thread guard), and reads `data.unity3d` from the APK. The
NDK shims cover the looper, the frame callback, sensors, hardware buffers
and the media format keys. On an ARM64 machine the same loader can call
`JNI_OnLoad`; that path has no test here.

## Textures and models

The game page has a **Textures and models** row. It opens a viewer for the
assets of that game. **Extract** reads the OBB with UnityPy, then the page
lists every PNG as a thumbnail and every OBJ as a wireframe with its vertex
and face count and its size. Press a texture to see it full size. Press a
model to draw it. The folder button opens any other folder of exported
assets.

On this machine I exported `Weapon_M9` (5 meshes, 2 textures) and the page
showed both textures and drew the hammer mesh with 364 verts and 292 faces.

![Texture viewer](docs/screenshot-textures.png)

![Model viewer](docs/screenshot-models.png)

## Tools

Inspect the native libraries and get the loader's work list:

```bash
PYTHONPATH=src python3 -m lac_linux.elfreport path/to/lib*.so
```

It lists each library's imports, which Android library it needs, and which
symbols are JNI calls into Java.

Extract assets from the bundles (needs UnityPy, see `requirements-tools.txt`):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-tools.txt

.venv/bin/python tools/lac_assets.py list <input>
.venv/bin/python tools/lac_assets.py search <input> 'ak47|rifle|heli|car'
.venv/bin/python tools/lac_assets.py export <input> out/ --types Texture2D,Mesh
.venv/bin/python tools/lac_assets.py prefab <input> out/ 'Weapon_(AKM|M4|M9)'
```

`prefab` is the useful one for models. It finds a GameObject by name, walks its
children, and writes every mesh as OBJ and every material texture as PNG, plus
a `manifest.json` with the parts. From the OBB bundle:

```
Weapon_AKM: 5 meshes (body, cover, mag, safety, trigger), 3 textures
Weapon_UZI: 10 meshes, 3 textures
Weapon_M1014: 5 meshes, 2 textures
Weapon_M9: 5 meshes, 2 textures
Weapon_AWSM: 5 meshes, 3 textures
Weapon_AR15: 2 meshes, 2 textures
```

The bundle holds 951 meshes, 1225 textures, 768 materials, 499 audio clips and
16 406 GameObjects, so the same command works for cars, helicopters and map
pieces once you know their names (`search` finds them).

## Roadmap

- [x] Library UI, XAPK import, game details, runtime report
- [x] Binding editor for foot, car and helicopter, plus mouse settings
- [x] Key table (evdev and Android codes) and event builder with pointer capture
- [x] Android-shaped storage, OBB placement, path map
- [x] ELF import report, asset extraction (textures, meshes, whole prefabs)
- [x] Debian package
- [x] ELF loader for AArch64: segments, relocations, symbol resolution
- [x] Shims: `liblog`, `libandroid` assets (real APK reading), `libEGL` to the host
- [x] Looper, frame callback, sensors, hardware buffers, media format keys
- [ ] `libmediandk`: calls answer `ENOSYS`, so video has no path
- [ ] IL2CPP bring-up: entry points found, but no Java layer or application context yet
- [x] Pointer capture and relative mouse as Android motion events
- [x] Mouse look through a virtual gamepad (right stick, L2 aim toggle, R2 fire)
- [x] Key events as Android key codes, driven by the bindings
- [x] x86-64 translator route (bifrost-emu)
- [ ] ARM64 host launch (loader maps and relocates; execution untested)
- [x] Texture and model viewer inside the app

## Credits

Written by [Uzair Mughal](https://uzair.is-a.dev).

The runtime approach follows the open-source Roblox-on-Linux projects, mainly
[Cordial](https://github.com/luohoa97/cordial) (GPL-3.0) and
[mocktail](https://github.com/komaruworld/mocktail) (Apache-2.0). They mapped out
the Android-library-on-glibc problem first. No code from either project is used
here.

The UI follows the GNOME design language, with libadwaita and the library
layout of GNOME Boxes.

Asset reading uses [UnityPy](https://github.com/K0lb3/UnityPy).

Los Angeles Crimes belongs to its authors. This project ships no game code,
assets or APK and is not affiliated with them. Bring your own copy.

## License

GPL-3.0-or-later. See `LICENSE`.
