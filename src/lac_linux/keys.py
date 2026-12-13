"""Key and mouse translation for the game.

Three names for the same key:

- the binding stored in game.json ("W", "space", "mouse1")
- the Linux evdev code the loader sends (KEY_W = 17)
- the Android key code the game expects (AKEYCODE_W = 51)

Sources: the game's own InputManager axes, the Linux input-event-codes header
and Android's KeyEvent. Run `python3 -m lac_linux.keys` for the table.
"""

from __future__ import annotations

import sys

# binding -> (evdev code, android key code, evdev name)
KEYS = {
    "escape": (1, 111, "KEY_ESC"),
    "1": (2, 8, "KEY_1"),
    "2": (3, 9, "KEY_2"),
    "3": (4, 10, "KEY_3"),
    "4": (5, 11, "KEY_4"),
    "5": (6, 12, "KEY_5"),
    "6": (7, 13, "KEY_6"),
    "7": (8, 14, "KEY_7"),
    "8": (9, 15, "KEY_8"),
    "9": (10, 16, "KEY_9"),
    "0": (11, 7, "KEY_0"),
    "backspace": (14, 67, "KEY_BACKSPACE"),
    "tab": (15, 61, "KEY_TAB"),
    "q": (16, 45, "KEY_Q"),
    "w": (17, 51, "KEY_W"),
    "e": (18, 33, "KEY_E"),
    "r": (19, 46, "KEY_R"),
    "t": (20, 48, "KEY_T"),
    "y": (21, 53, "KEY_Y"),
    "u": (22, 49, "KEY_U"),
    "i": (23, 37, "KEY_I"),
    "o": (24, 43, "KEY_O"),
    "p": (25, 44, "KEY_P"),
    "return": (28, 66, "KEY_ENTER"),
    "control_l": (29, 113, "KEY_LEFTCTRL"),
    "a": (30, 29, "KEY_A"),
    "s": (31, 47, "KEY_S"),
    "d": (32, 32, "KEY_D"),
    "f": (33, 34, "KEY_F"),
    "g": (34, 35, "KEY_G"),
    "h": (35, 36, "KEY_H"),
    "j": (36, 38, "KEY_J"),
    "k": (37, 39, "KEY_K"),
    "l": (38, 40, "KEY_L"),
    "shift_l": (42, 59, "KEY_LEFTSHIFT"),
    "shift_r": (54, 60, "KEY_RIGHTSHIFT"),
    "alt_l": (56, 57, "KEY_LEFTALT"),
    "space": (57, 62, "KEY_SPACE"),
    "caps_lock": (58, 115, "KEY_CAPSLOCK"),
    "z": (44, 54, "KEY_Z"),
    "x": (45, 52, "KEY_X"),
    "c": (46, 31, "KEY_C"),
    "v": (47, 50, "KEY_V"),
    "b": (48, 30, "KEY_B"),
    "n": (49, 42, "KEY_N"),
    "m": (50, 41, "KEY_M"),
    "control_r": (97, 114, "KEY_RIGHTCTRL"),
    "alt_r": (100, 58, "KEY_RIGHTALT"),
    "left": (105, 21, "KEY_LEFT"),
    "right": (106, 22, "KEY_RIGHT"),
    "up": (103, 19, "KEY_UP"),
    "down": (108, 20, "KEY_DOWN"),
    "delete": (111, 112, "KEY_DELETE"),
    "win": (125, 117, "KEY_LEFTMETA"),
}

# Linux mouse buttons (evdev) and the Android motion button bit they set.
MOUSE = {
    "mouse1": (0x110, 1 << 0, "BTN_LEFT"),     # primary, fire
    "mouse2": (0x111, 1 << 1, "BTN_RIGHT"),    # secondary, aim
    "mouse3": (0x112, 1 << 2, "BTN_MIDDLE"),
    "mouse4": (0x113, 1 << 3, "BTN_SIDE"),
    "mouse5": (0x114, 1 << 4, "BTN_EXTRA"),
}

LOOK = "mouse-look"

# The controls the game's Unity InputManager actually defines, so our default
# profile and the game agree. Left from `InputManager`:
GAME_AXES = {
    "Horizontal": ("left", "right", "a", "d"),
    "Vertical": ("down", "up", "s", "w"),
    "Fire1": ("mouse1",),
    "Fire2": ("mouse2",),
    "Jump": ("space",),
    "Submit": ("return",),
    "Cancel": ("escape",),
    "LeftShift": ("shift_l",),
    "LeftCtrl": ("control_l",),
    "E": ("e",),
    "Q": ("q",),
    "R": ("r",),
    "Tab": ("tab",),
    "F": ("f",),
    "C": ("c",),
    "T": ("t",),
    "L": ("l",),
    "V": ("v",),
    "H": ("h",),
    "J": ("j",),
    "K": ("k",),
    "O": ("o",),
    "Backspace": ("backspace",),
    "0-9": tuple(str(n) for n in range(10)),
}

MODIFIER_ALIASES = {
    "shift": "shift_l",
    "lshift": "shift_l",
    "rshift": "shift_r",
    "ctrl": "control_l",
    "control": "control_l",
    "lctrl": "control_l",
    "rctrl": "control_r",
    "alt": "alt_l",
    "meta": "super",
    "super": "win",
    "enter": "return",
    "esc": "escape",
    "spacebar": "space",
}


def normalise(binding: str) -> str:
    """Turn a GTK key name or a friendly name into our table key."""
    if not binding:
        return ""
    value = binding.strip()
    lower = value.lower()
    if lower in KEYS or lower in MOUSE or lower == LOOK:
        return lower
    if lower in MODIFIER_ALIASES:
        return MODIFIER_ALIASES[lower]
    swapped = "_".join(reversed(lower.split("_"))) if "_" in lower else lower
    if swapped in KEYS:
        return swapped
    if len(value) == 1 and lower in KEYS:
        return lower
    return lower


def evdev_code(binding: str) -> int | None:
    key = normalise(binding)
    if key in KEYS:
        return KEYS[key][0]
    if key in MOUSE:
        return MOUSE[key][0]
    return None


def android_keycode(binding: str) -> int | None:
    key = normalise(binding)
    if key in KEYS:
        return KEYS[key][1]
    return None


def android_button(binding: str) -> int | None:
    key = normalise(binding)
    if key in MOUSE:
        return MOUSE[key][1]
    return None


def android_name(binding: str) -> str:
    key = normalise(binding)
    if key == LOOK:
        return "AXIS_X / AXIS_Y"
    if key in MOUSE:
        return MOUSE[key][2]
    if key in KEYS:
        return KEYS[key][2]
    return "unmapped"


def resolve(profile: dict, context: str, binding: str) -> str | None:
    """Which action does this binding run in this context?"""
    key = normalise(binding)
    for action, value in (profile.get(context) or {}).items():
        if normalise(value) == key:
            return action
    return None


def table(profile: dict | None = None) -> str:
    lines = ["binding        evdev  android  key"]
    seen = set()
    for context, bindings in (profile or {}).items():
        lines.append(f"[{context}]")
        for action, binding in bindings.items():
            key = normalise(binding)
            if key in seen:
                continue
            seen.add(key)
            if key == LOOK:
                lines.append(f"  {action:<14} {'axis':<7} {'motion':<8} relative pointer")
                continue
            if key in MOUSE:
                code, bit, name = MOUSE[key]
                lines.append(f"  {action:<14} {code:<7} {'0x%x' % bit:<8} {name}")
                continue
            if key in KEYS:
                code, android, name = KEYS[key]
                lines.append(f"  {action:<14} {code:<7} {android:<8} {name}")
            else:
                lines.append(f"  {action:<14} {'-':<7} {'-':<8} {binding} (unmapped)")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    from .library import load_library

    games = load_library()
    if not games:
        print("No game in the library.")
        return 1
    from . import inputmap

    profile = inputmap.merged(games[0].game_input)
    print(table(profile))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
