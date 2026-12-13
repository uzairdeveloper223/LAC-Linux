"""Turn desktop input into Android input events.

The loader needs three kinds of event from the game's window:

- a key event when a binding goes down or up
- a motion event for a mouse button
- a motion event for relative pointer movement (mouse look)

Pointer capture and sensitivity live here, so the game sees one absolute
position and a stream of relative moves, the way Android does.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from . import keys


class Action(IntEnum):
    DOWN = 0
    UP = 1
    MOVE = 2


# Android source bits.
SOURCE_MOUSE = 0x00002002
SOURCE_TOUCHSCREEN = 0x00001002


@dataclass
class KeyEvent:
    action: Action
    keycode: int
    binding: str
    android_name: str


@dataclass
class MotionEvent:
    action: Action
    x: float
    y: float
    buttons: int = 0
    source: int = SOURCE_MOUSE
    relative: bool = False


class Pointer:
    """Absolute pointer inside the game's surface, with mouse look."""

    def __init__(self, width: int = 1920, height: int = 1080,
                 sensitivity: float = 1.0, invert_y: bool = False,
                 capture: bool = True):
        self.width = width
        self.height = height
        self.sensitivity = sensitivity
        self.invert_y = invert_y
        self.capture = capture
        self.x = width / 2
        self.y = height / 2

    def resize(self, width: int, height: int) -> None:
        self.width = max(1, width)
        self.height = max(1, height)
        self.x = min(self.x, self.width)
        self.y = min(self.y, self.height)

    def move(self, dx: float, dy: float) -> tuple[float, float]:
        """Relative mouse motion. Returns the new absolute position."""
        if self.invert_y:
            dy = -dy
        self.x = min(max(self.x + dx * self.sensitivity, 0), self.width)
        self.y = min(max(self.y + dy * self.sensitivity, 0), self.height)
        return self.x, self.y

    def warp(self, x: float, y: float) -> tuple[float, float]:
        self.x = min(max(x, 0), self.width)
        self.y = min(max(y, 0), self.height)
        return self.x, self.y


class Router:
    """Resolves a binding in a context and builds the Android event."""

    def __init__(self, profile: dict, context: str = "on_foot",
                 pointer: Pointer | None = None):
        self.profile = profile
        self.context = context
        self.pointer = pointer or Pointer()
        self.held_buttons = 0
        self.held_keys: dict[str, int] = {}

    def set_context(self, context: str) -> None:
        self.context = context

    def key(self, binding: str, down: bool) -> KeyEvent | None:
        resolved = keys.resolve(self.profile, self.context, binding)
        if resolved is None:
            return None
        key = keys.normalise(binding)
        if key in keys.MOUSE:
            return None
        code = keys.android_keycode(binding)
        if code is None:
            return None
        if down:
            self.held_keys[key] = code
        else:
            self.held_keys.pop(key, None)
        return KeyEvent(
            action=Action.DOWN if down else Action.UP,
            keycode=code,
            binding=resolved,
            android_name=keys.android_name(binding),
        )

    def mouse(self, binding: str, down: bool) -> MotionEvent | None:
        resolved = keys.resolve(self.profile, self.context, binding)
        if resolved is None:
            return None
        bit = keys.android_button(binding)
        if bit is None:
            return None
        if down:
            self.held_buttons |= bit
            action = Action.DOWN
        else:
            self.held_buttons &= ~bit
            action = Action.UP
        return MotionEvent(action=action, x=self.pointer.x, y=self.pointer.y,
                           buttons=self.held_buttons)

    def look(self, dx: float, dy: float) -> MotionEvent:
        x, y = self.pointer.move(dx, dy)
        return MotionEvent(action=Action.MOVE, x=x, y=y,
                           buttons=self.held_buttons, relative=True)

    def tap(self, x: float, y: float) -> list[MotionEvent]:
        """A touch tap, for menus that only take touch."""
        self.pointer.warp(x, y)
        down = MotionEvent(Action.DOWN, x, y, 1, SOURCE_TOUCHSCREEN)
        up = MotionEvent(Action.UP, x, y, 0, SOURCE_TOUCHSCREEN)
        return [down, up]


def demo() -> None:
    from . import inputmap

    router = Router(inputmap.defaults(), "on_foot")
    print("W down ->", router.key("W", True))
    print("mouse1 down ->", router.mouse("mouse1", True))
    print("look 40,10 ->", router.look(40, 10))
    print("mouse1 up ->", router.mouse("mouse1", False))
    router.set_context("helicopter")
    print("Shift_L down ->", router.key("Shift_L", True))


if __name__ == "__main__":
    demo()
