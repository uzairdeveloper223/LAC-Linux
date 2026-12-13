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
