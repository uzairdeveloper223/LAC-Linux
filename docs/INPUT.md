# Input: what the game itself defines

Read from `assets/bin/Data/data.unity3d` with `tools/lac_assets.py`. The game
ships a Unity `InputManager` with **52 axes**. That means it already accepts a
keyboard and a mouse; this is not a touch-only build.

| Axis | Positive | Negative | Alt |
| --- | --- | --- | --- |
| Horizontal | right | left | d |
| Vertical | up | down | w |
| Fire1 | mouse 0 | | |
| Fire2 | mouse 1 | | |
| Fire3 | mouse 2 | | |
| Jump | space | | joystick button 2 |
| Submit | return | | |
| Cancel | escape | | joystick button 10 |
| LeftShift | left shift | | joystick button 0 |
| LeftCtrl | left ctrl | | |
| E | e | | |
| Q | q | | |
| R | r | | joystick button 1 |
| Tab | tab | | joystick button 4 |
| F | f | | joystick button 3 |
| W / A / S / D | single keys | | |
| C | c | | |
| L / V / T | single keys | | |
| H | h | | joystick button 8 |
| J / K / O | single keys | | |
| Backspace | backspace | | joystick button 13 |
| 0-9 | number keys | | |

Gamepad axes are there too: `Ps4_RH`, `Ps4_RV`, `D-PadHorizontal`,
`D-PadVertical`, `PS4_R2`, `PS4_L2`, `PS4_R1`, `PS4_LS`, `PS4_RS`, `PS4_PS`.

`EnterVehicle` and `ExitVehicle` appear in `global-metadata.dat`. The rest of
the gameplay actions are inside `libil2cpp.so` and show as short class names in
the metadata, so the binding UI groups actions by context (foot, car, heli)
rather than by internal method name.

## From key to event

`src/lac_linux/keys.py` holds the three names for each key:

| Binding | evdev | Android keycode |
| --- | --- | --- |
| `W` | 17 (`KEY_W`) | 51 (`AKEYCODE_W`) |
| `space` | 57 | 62 |
| `shift_l` | 42 | 59 |
| `mouse1` | 0x110 (`BTN_LEFT`) | button bit `1` |
| `mouse2` | 0x111 (`BTN_RIGHT`) | button bit `2` |

Check the table for your own profile:

```bash
PYTHONPATH=src python3 -m lac_linux.keys
```

## Pointer

`src/lac_linux/input_events.py` keeps the pointer position in surface pixels.
Mouse look adds the relative delta times sensitivity, with an optional inverted
Y axis. Button state becomes the Android button mask. `tap()` makes a
touchscreen down/up pair for menus that ignore the mouse.

The loader will feed these events to the game through `libandroid`'s input
queue. The binding values come from `game.json`, so a change in the app is a
change in what the game receives.

# How bifrost-emu hands input to the app

Read from the emulator binary (`strings`) and from the asgard sources that
ship beside it in `~/.local/share/bifrost/asgard/Scripts/Android`.

- The Android window takes the host pointer as a **touchscreen**. The
  `android-window` code logs `no gamepads: …` when SDL sees no controller, so
  a pad is a separate path: SDL gamepads become Android gamepad input.
- `[android] controller` is a per-app setting, passed as
  `BIFROST_ANDROID_CONTROLLER`: `auto` (default), `gamepad` or `cursor`. In
  `auto`, holding Start and Select on a pad turns on a touch cursor.
  `gamepad` never does, and gives the game Start and Select.
- `BIFROST_ANDROID_BACK_KEY` picks what sends Android Back (Esc by default).
  `BIFROST_ANDROID_ENTER_KEY` picks what Enter sends outside a text field
  (`enter`, `dpad_center` or `button_a`).
- `BIFROST_INPUT_TRACE=1` and `BIFROST_INPUT_WATCH` trace input dispatch.
- `BIFROST_ANDROID_RESOLUTION` sets the short side in pixels; the host window
  scales that panel.

So the game cannot receive a host mouse: it receives a finger. The pad is the
only route that reaches a joystick axis, which is why this app makes one.

# What the game says about itself at run time

The emulator copies the app's Unity log to
`~/.local/share/bifrost/android/<package>/managed/sessions/<id>/stdout.log`.
The game logs its own state there, and `src/lac_linux/gamestate.py` follows
that file:

```
[NetworkManager] Server scene changed: Island
[NetworkManager] Client scene changed.
[PlayerControl] <name> Respawned.
[Editor] Spawn more cars by typing "/summon king" on chat.
APP_PAUSED / APP_STOPPED
```

The scene name is the reliable signal. `BeforeMenu` is the title screen,
scene names with `Editor` in them are the map editor, and a world scene such
as `Island` means the player is in the game. Pause, phone and map menus are
drawn over the same scene; the reader stays on `game` there, so the player
frees the pointer with the hotkey instead of a scene change.

The game's metadata and asset bundles also show the editor is a real part of
the build: `EditorChunk`, `EditorObjects`, `EditorMap`, `EditorMenu`,
`EditorTriggerBox`, `CmdGetEditorData` and `CmdSyncEditorObj`. The editor is a
network command pair, so the pointer must stay a normal pointer there.

# Pad, capture and the game window

`src/lac_linux/gamepad.py` runs beside the game and does three things:

1. Makes one uinput DualShock 4. A lock file makes sure only one exists; a
   second helper would make a second controller and Android could take the
   dead one. A helper that survives a launch was the main reason the pad
   worked once and then stopped.
2. Reports when the pad node exists. The window waits for that file before it
   starts the emulator, so SDL never enumerates an empty controller list.
3. Grabs the X pointer (`src/lac_linux/x11.py`) with an invisible cursor and
   confines it to the game window, but only while `gamestate` says the player
   is in a world scene. The game then receives no touch drags from the
   desktop pointer, and the desktop receives no clicks from the player.

The pointer grab alone does not stop the emulator: SDL reads the pointer as
XInput2 **relative motion**, and raw XInput2 events pass a pointer grab. So the
helper also takes every XInput2 pointer device with an empty-mask device grab
(the same thing `xinput disable` does). The X server then reports nothing from
those devices to any X client, and the game gets only the pad. The grab ends
when the helper exits or is killed, so the mouse cannot stay dead.

Controls:

- Left mouse button: fire (R2, held while pressed).
- Right mouse button: aim on and off (L2, a toggle, not a hold).
- Mouse motion: look, through the right stick.
- **F9** toggles the capture. **Middle click** frees the pointer.
- A **left click inside the game window** takes the pointer back when the
  game is in a world scene.
- Losing the world scene (menu, editor, app paused) releases the pointer and
  centres the stick.
- The **Input status** row on the game page shows the mode, the scene and
  whether the pointer is captured, from the helper's status file in
  `$XDG_RUNTIME_DIR`.

The window is found by title or class (`Los Angeles Crimes`, `bifrost`, the
package name) through Xlib; no extra package is needed. This works in a
Wayland session because bifrost draws with SDL on X11 through XWayland.
