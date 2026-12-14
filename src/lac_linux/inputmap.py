"""Keyboard / mouse bindings for the game, grouped the way LAC plays."""

from __future__ import annotations

# Shown in the UI, in this order. Each group is a movement context in the game.
GROUPS = [
    {
        "id": "on_foot",
        "title": "On Foot",
        "subtitle": "Walking, aiming, shooting",
        "actions": [
            ("move_forward", "Move forward"),
            ("move_back", "Move back"),
            ("move_left", "Move left"),
            ("move_right", "Move right"),
            ("look", "Look around"),
            ("sprint", "Sprint"),
            ("jump", "Jump"),
            ("crouch", "Crouch"),
            ("fire", "Fire"),
            ("aim", "Aim"),
            ("reload", "Reload"),
            ("interact", "Interact / enter vehicle"),
            ("weapon_next", "Next weapon"),
            ("weapon_1", "Weapon slot 1"),
            ("weapon_2", "Weapon slot 2"),
            ("phone", "Phone / menu"),
        ],
    },
    {
        "id": "vehicle",
        "title": "Car",
        "subtitle": "Cars and bikes",
        "actions": [
            ("steer_left", "Steer left"),
            ("steer_right", "Steer right"),
            ("throttle", "Accelerate"),
            ("brake", "Brake / reverse"),
            ("handbrake", "Handbrake"),
            ("horn", "Horn"),
            ("lights", "Lights"),
            ("look", "Look around"),
            ("exit", "Enter / exit vehicle"),
        ],
    },
    {
        "id": "bike",
        "title": "Bike",
        "subtitle": "Motorcycle",
        "actions": [
            ("steer_left", "Steer left"),
            ("steer_right", "Steer right"),
            ("throttle", "Accelerate"),
            ("brake", "Brake"),
            ("handbrake", "Rear brake / drift"),
            ("lights", "Lights"),
            ("look", "Look around"),
            ("exit", "Get off the bike"),
        ],
    },
    {
        "id": "helicopter",
        "title": "Helicopter",
        "subtitle": "Rotary wing",
        "actions": [
            ("yaw_left", "Yaw left"),
            ("yaw_right", "Yaw right"),
            ("pitch_up", "Nose down / forward"),
            ("pitch_down", "Nose up / climb"),
            ("throttle_up", "Throttle up"),
            ("throttle_down", "Throttle down"),
            ("lights", "Lights"),
            ("fire", "Fire"),
            ("exit", "Exit helicopter"),
        ],
    },
    {
        "id": "camera",
        "title": "Camera",
        "subtitle": "Look, zoom and view",
        "actions": [
            ("look", "Look around"),
            ("toggle_view", "First / third person"),
            ("zoom_in", "Zoom in"),
            ("zoom_out", "Zoom out"),
        ],
    },
    {
        "id": "menus",
        "title": "Menus",
        "subtitle": "Phone, map and confirmation",
        "actions": [
            ("phone", "Phone / pause"),
            ("confirm", "Confirm"),
            ("back", "Back"),
            ("up", "Up"),
            ("down", "Down"),
            ("left", "Left"),
            ("right", "Right"),
        ],
    },
]

# Which binding catalog each group uses. Shared actions ("look", "exit")
# use the value from the first group that defines them.
DEFAULT_BINDINGS = {
    "on_foot": {
        "move_forward": "W",
        "move_back": "S",
        "move_left": "A",
        "move_right": "D",
        "look": "mouse-look",
        "sprint": "Shift_L",
        "jump": "space",
        "crouch": "C",
        "fire": "mouse1",
        "aim": "mouse2",
        "reload": "R",
        "interact": "E",
        "weapon_next": "Q",
        "weapon_1": "1",
        "weapon_2": "2",
        "phone": "Tab",
    },
    "vehicle": {
        "steer_left": "A",
        "steer_right": "D",
        "throttle": "W",
        "brake": "S",
        "handbrake": "space",
        "horn": "H",
        "lights": "L",
        "look": "mouse-look",
        "exit": "F",
    },
    "bike": {
        "steer_left": "A",
        "steer_right": "D",
        "throttle": "W",
        "brake": "S",
        "handbrake": "space",
        "lights": "L",
        "look": "mouse-look",
        "exit": "F",
    },
    "helicopter": {
        "yaw_left": "A",
        "yaw_right": "D",
        "pitch_up": "W",
        "pitch_down": "S",
        "throttle_up": "Shift_L",
        "throttle_down": "Control_L",
        "lights": "L",
        "fire": "mouse1",
        "exit": "F",
    },
    "camera": {
        "look": "mouse-look",
        "toggle_view": "V",
        "zoom_in": "mouse3",
        "zoom_out": "mouse4",
    },
    "menus": {
        "phone": "Tab",
        "confirm": "return",
        "back": "escape",
        "up": "up",
        "down": "down",
        "left": "left",
        "right": "right",
    },
}

DEFAULT_SETTINGS = {
    "capture_mouse": True,
    "gamepad": True,
    "gamepad_sensitivity": 1.0,
    "sensitivity": 1.0,
    "invert_y": False,
    "left_handed": False,
    "resolution": "540",
}

# Render sizes offered in the UI, as the short side in pixels. Smaller sizes
# help a weak GPU and a translation-heavy CPU more than anything else.
RESOLUTIONS = [
    ("720", "1280 x 720, sharpest"),
    ("540", "960 x 540, recommended"),
    ("450", "800 x 450, fastest"),
]

FIXED_LABELS = {
    "mouse-look": "Mouse look",
    "mouse1": "Mouse 1",
    "mouse2": "Mouse 2",
    "mouse3": "Mouse 3",
    "mouse4": "Mouse 4",
    "mouse5": "Mouse 5",
}


def defaults() -> dict:
    return {group: dict(bindings) for group, bindings in DEFAULT_BINDINGS.items()}


def merged(saved: dict | None) -> dict:
    """Fill gaps in a saved map with defaults so new actions appear."""
    result = defaults()
    for group, bindings in (saved or {}).items():
        if group in result and isinstance(bindings, dict):
            result[group].update({k: v for k, v in bindings.items() if isinstance(v, str)})
    return result


def settings_merged(saved: dict | None) -> dict:
    result = dict(DEFAULT_SETTINGS)
    if isinstance(saved, dict):
        result.update({k: v for k, v in saved.items() if k in result})
    return result


def label_for(binding: str) -> str:
    if binding in FIXED_LABELS:
        return FIXED_LABELS[binding]
    key = binding.lower()
    names = {
        "space": "Space",
        "shift_l": "Left Shift",
        "shift_r": "Right Shift",
        "control_l": "Left Ctrl",
        "control_r": "Right Ctrl",
        "alt_l": "Left Alt",
        "alt_r": "Right Alt",
        "tab": "Tab",
        "escape": "Esc",
        "return": "Enter",
        "backspace": "Backspace",
        "caps_lock": "Caps Lock",
        "up": "Up",
        "down": "Down",
        "left": "Left",
        "right": "Right",
    }
    if key in names:
        return names[key]
    if len(binding) == 1:
        return binding.upper()
    return binding
