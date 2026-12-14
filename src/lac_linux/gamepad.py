"""A virtual gamepad and a captured pointer for the game.

Why a pad: bifrost-emu gives Android a touchscreen, so the host pointer
arrives as a finger. The game's InputManager has a Mouse X axis, but it never
moves, because no mouse reaches Android. The same InputManager has the full
PlayStation layout (Ps4_RH, Ps4_RV, d-pad, L2, R2 and the buttons), so a
controller does reach the game. This module makes a uinput DualShock 4 and
feeds it: mouse motion is the right stick, the left button fires (R2), and the
right button turns aim on and off (L2).

Why a capture: the pad alone does not stop the emulator from reading the
desktop pointer. While the player is in a world scene, this process grabs the
X pointer and also takes every XInput2 pointer device away from the other
clients, so the game receives no touch drags and no accidental taps. Press F9
or the middle button to let go; the pad keeps working on foot, and the pointer
is free for menus, the phone and the editor.
"""

from __future__ import annotations

import ctypes
import fcntl
import glob
import json
import math
import os
import signal
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# input-event-codes.h values used here.
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
SYN_REPORT = 0
REL_X, REL_Y, REL_WHEEL = 0, 1, 8
ABS_X, ABS_Y, ABS_Z = 0, 1, 2
ABS_RX, ABS_RY, ABS_RZ = 3, 4, 5
ABS_HAT0X, ABS_HAT0Y = 16, 17
BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST = 0x130, 0x131, 0x133, 0x134
BTN_TL, BTN_TR, BTN_TL2, BTN_TR2 = 0x136, 0x137, 0x138, 0x139
BTN_SELECT, BTN_START, BTN_MODE = 0x13A, 0x13B, 0x13C
BTN_THUMBL, BTN_THUMBR = 0x13D, 0x13E
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
KEY_ESC, KEY_F9 = 1, 67

BUS_USB = 0x03
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

DEVICE_NAME = "Wireless Controller"
VENDOR, PRODUCT = 0x054C, 0x05C4  # Sony, DualShock 4

TOGGLE_KEY = KEY_F9


class UInputUserDev(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char * 80),
        ("bustype", ctypes.c_uint16),
        ("vendor", ctypes.c_uint16),
        ("product", ctypes.c_uint16),
        ("version", ctypes.c_uint16),
        ("ff_effects_max", ctypes.c_uint32),
        ("absmax", ctypes.c_int32 * 64),
        ("absmin", ctypes.c_int32 * 64),
        ("absfuzz", ctypes.c_int32 * 64),
        ("absflat", ctypes.c_int32 * 64),
    ]


class VirtualPad:
    """A uinput controller with the axes the game reads."""

    AXES = (ABS_X, ABS_Y, ABS_RX, ABS_RY, ABS_Z, ABS_RZ, ABS_HAT0X, ABS_HAT0Y)
    BUTTONS = (BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR,
               BTN_TL2, BTN_TR2, BTN_SELECT, BTN_START, BTN_MODE,
               BTN_THUMBL, BTN_THUMBR)

    def __init__(self, name: str = DEVICE_NAME):
        self.name = name
        self.fd = -1
        self.path: Path | None = None
        self.stick = [0.0, 0.0]
        self.fired = False
        self.aiming = False

    def open(self) -> None:
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_REL)
        for button in self.BUTTONS:
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, button)
        for axis in self.AXES:
            fcntl.ioctl(self.fd, UI_SET_ABSBIT, axis)
        device = UInputUserDev()
        device.name = self.name.encode()[:79]
        device.bustype = BUS_USB
        device.vendor = VENDOR
        device.product = PRODUCT
        device.version = 0x0114
        for axis in range(64):
            device.absmax[axis] = 32767
            device.absmin[axis] = -32767
        for axis in (ABS_HAT0X, ABS_HAT0Y):
            device.absmax[axis] = 1
            device.absmin[axis] = -1
        for axis in (ABS_Z, ABS_RZ):
            device.absmin[axis] = 0
            device.absmax[axis] = 255
        os.write(self.fd, bytes(device))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        self.path = self._find()

    def _find(self) -> Path | None:
        for _ in range(40):
            for sysname in glob.glob("/sys/class/input/event*/device/name"):
                try:
                    if Path(sysname).read_text().strip() != self.name:
                        continue
                except OSError:
                    continue
                node = Path("/dev/input") / Path(sysname).parent.parent.name
                if node.exists():
                    return node
            time.sleep(0.025)
        return None

    def _emit(self, kind: int, code: int, value: int) -> None:
        if self.fd < 0:
            return
        now = time.time()
        packed = struct.pack("llHHi", int(now), int((now % 1) * 1_000_000), kind, code, value)
        try:
            os.write(self.fd, packed)
        except OSError:
            pass

    def sync(self) -> None:
        self._emit(EV_SYN, SYN_REPORT, 0)

    def axis(self, code: int, value: int) -> None:
        self._emit(EV_ABS, code, max(-32767, min(32767, value)))

    def trigger(self, code: int, value: int) -> None:
        self._emit(EV_ABS, code, max(0, min(255, value)))

    def button(self, code: int, down: bool) -> None:
        self._emit(EV_KEY, code, 1 if down else 0)

    def right_stick(self, x: float, y: float) -> None:
        self.stick = [x, y]
        self.axis(ABS_RX, int(max(-1.0, min(1.0, x)) * 32767))
        self.axis(ABS_RY, int(max(-1.0, min(1.0, y)) * 32767))
        self.sync()

    def fire(self, down: bool) -> None:
        if down == self.fired:
            return
        self.fired = down
        self.button(BTN_TR, down)
        self.trigger(ABS_RZ, 255 if down else 0)
        self.sync()

    def aim(self, down: bool) -> None:
        if down == self.aiming:
            return
        self.aiming = down
        self.button(BTN_TL, down)
        self.trigger(ABS_Z, 255 if down else 0)
        self.sync()

    def neutral(self) -> None:
        """Centre the stick and let go of both triggers."""
        self.fire(False)
        self.aim(False)
        self.right_stick(0.0, 0.0)

    def close(self) -> None:
        if self.fd >= 0:
            try:
                self.neutral()
                fcntl.ioctl(self.fd, UI_DEV_DESTROY)
            finally:
                os.close(self.fd)
                self.fd = -1


# ---------------------------------------------------------------- mouse input

def _device_name(path: Path) -> str:
    try:
        return (path / "device" / "name").read_text().strip()
    except OSError:
        return ""


def _capability(path: Path, kind: str) -> int:
    try:
        text = (path / "device" / "capabilities" / kind).read_text().strip()
    except OSError:
        return 0
    total = 0
    for index, word in enumerate(text.split()):
        try:
            total |= int(word, 16) << (64 * index)
        except ValueError:
            continue
    return total


def mouse_devices() -> list[tuple[Path, str]]:
    """Event nodes that report relative motion, best first."""
    found: list[tuple[Path, str]] = []
    for sysdir in sorted(glob.glob("/sys/class/input/event*")):
        path = Path(sysdir)
        caps = _capability(path, "rel")
        if not (caps & (1 << REL_X)) or not (caps & (1 << REL_Y)):
            continue
        name = _device_name(path)
        node = Path("/dev/input") / path.name
        if node.exists():
            found.append((node, name))
    found.sort(key=lambda item: (0 if "mouse" in item[1].lower() else 1, item[0].name))
    return found


def keyboard_devices() -> list[tuple[Path, str]]:
    """Event nodes that report key presses, with the ones that have F9 first."""
    found: list[tuple[int, Path, str]] = []
    for sysdir in sorted(glob.glob("/sys/class/input/event*")):
        path = Path(sysdir)
        caps = _capability(path, "key")
        if not (caps >> 30) & 1:
            continue  # no KEY_A: not a keyboard
        node = Path("/dev/input") / path.name
        if node.exists():
            found.append((0 if (caps >> TOGGLE_KEY) & 1 else 1, node, _device_name(path)))
    found.sort(key=lambda item: item[0])
    return [(node, name) for _rank, node, name in found]


@dataclass
class MouseState:
    dx: int = 0
    dy: int = 0
    left: bool = False
    right: bool = False
    middle: bool = False
    wheel: int = 0


class EventReader:
    """Reads evdev events from one node without a library.

    The node is reopened when the kernel reports a fault, and a new node is
    picked when the device is gone (an unplugged mouse, a sleeping pad), so
    the helper does not go deaf halfway through a game.
    """

    def __init__(self, node: Path):
        self.node = node
        self.fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)

    def _new_node(self) -> Path | None:
        return self.node if self.node.exists() else None

    def _reopen(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass
        node = self._new_node()
        if node is None:
            return
        try:
            self.fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
            self.node = node
        except OSError:
            pass

    def events(self) -> list[tuple[int, int, int]]:
        out: list[tuple[int, int, int]] = []
        while True:
            try:
                data = os.read(self.fd, 24 * 64)
            except BlockingIOError:
                break
            except OSError:
                self._reopen()
                break
            if not data:
                break
            for offset in range(0, len(data) - 23, 24):
                _sec, _usec, kind, code, value = struct.unpack_from("llHHi", data, offset)
                out.append((kind, code, value))
        return out

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


class MouseReader(EventReader):
    """Turns relative motion and buttons into one state per poll."""

    def __init__(self, node: Path):
        super().__init__(node)
        self.left = self.right = self.middle = False
        self.last = MouseState()

    def _new_node(self) -> Path | None:
        if self.node.exists():
            return self.node
        nodes = mouse_devices()
        return nodes[0][0] if nodes else None

    def poll(self) -> MouseState:
        state = MouseState()
        for kind, code, value in self.events():
            if kind == EV_REL:
                if code == REL_X:
                    state.dx += value
                elif code == REL_Y:
                    state.dy += value
                elif code == REL_WHEEL:
                    state.wheel += value
            elif kind == EV_KEY:
                if code == BTN_LEFT:
                    self.left = value != 0
                elif code == BTN_RIGHT:
                    self.right = value != 0
                elif code == BTN_MIDDLE:
                    self.middle = value != 0
        state.left, state.right, state.middle = self.left, self.right, self.middle
        self.last = state
        return state


class KeyboardReader:
    """Key presses from every keyboard, used only for the capture hotkey."""

    def __init__(self, nodes: list[Path]):
        self.readers: list[EventReader] = []
        for node in nodes[:4]:
            try:
                self.readers.append(EventReader(node))
            except OSError:
                continue

    def poll(self) -> set[int]:
        down: set[int] = set()
        for reader in self.readers:
            for kind, code, value in reader.events():
                if kind == EV_KEY and value == 1:
                    down.add(code)
        return down

    def close(self) -> None:
        for reader in self.readers:
            reader.close()


# --------------------------------------------------------------------- aiming

class Aim:
    """Turn mouse motion into right-stick deflection that eases to centre."""

    DECAY_PER_SECOND = 22.0

    def __init__(self, sensitivity: float = 1.0, invert_y: bool = False):
        self.sensitivity = sensitivity
        self.invert_y = invert_y
        self.x = 0.0
        self.y = 0.0

    def add(self, dx: int, dy: int) -> tuple[float, float]:
        scale = self.sensitivity / 8.0
        self.x += dx * scale
        self.y += dy * scale
        if self.invert_y:
            self.y = -self.y
        self.x = max(-1.0, min(1.0, self.x))
        self.y = max(-1.0, min(1.0, self.y))
        return self.x, self.y

    def tick(self, dt: float) -> tuple[float, float]:
        factor = math.exp(-self.DECAY_PER_SECOND * max(0.0, min(0.1, dt)))
        self.x *= factor
        self.y *= factor
        if abs(self.x) < 0.01:
            self.x = 0.0
        if abs(self.y) < 0.01:
            self.y = 0.0
        return self.x, self.y

    def reset(self) -> None:
        self.x = self.y = 0.0


# -------------------------------------------------------------------- capture

class Capture:
    """A grabbed pointer with an invisible cursor, tied to the game window."""

    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.x11 = None
        self.window: int | None = None
        self.rect: tuple[int, int, int, int] | None = None
        self.grabbed = False
        self.reason = ""
        self.held = 0
        try:
            from . import x11 as x11_module

            self.x11 = x11_module.X11()
        except (OSError, AttributeError, ValueError) as exc:
            self.reason = f"no X display: {exc}"
        self.last_look = 0.0

    def _say(self, text: str) -> None:
        if self.verbose:
            print(text, flush=True)

    def locate(self) -> bool:
        if self.x11 is None:
            return False
        found = self.x11.find_game_window()
        if found is None:
            self.window, self.rect = None, None
            return False
        self.window, self.rect = found
        return True

    def inside(self, x: int, y: int) -> bool:
        if self.rect is None:
            return False
        left, top, width, height = self.rect
        return left <= x < left + width and top <= y < top + height

    def begin(self) -> bool:
        if self.x11 is None:
            return False
        if not self.locate():
            self.reason = "game window not found"
            return False
        if not self.x11.grab(self.window):
            self.reason = "the X server refused the grab"
            return False
        self.grabbed = True
        self.held = self.x11.hold_pointer()
        self.reason = "captured"
        self.recentre(force=True)
        self._say(f"captured pointer in window 0x{self.window:x} {self.rect}, "
                  f"{self.held} pointer device(s) held")
        return True

    def recentre(self, force: bool = False) -> None:
        """Keep the hidden pointer near the middle of the game window."""
        if not self.grabbed or self.rect is None or self.x11 is None:
            return
        now = time.monotonic()
        if not force and now - self.last_look < 0.15:
            return
        self.last_look = now
        x, y, _mask = self.x11.pointer()
        left, top, width, height = self.rect
        centre = (left + width // 2, top + height // 2)
        if force or abs(x - centre[0]) > width // 4 or abs(y - centre[1]) > height // 4:
            self.x11.warp(*centre)

    def end(self) -> None:
        if self.grabbed and self.x11 is not None:
            self.x11.let_go_pointer()
            self.held = 0
            self.x11.release()
            self._say("released the pointer")
        self.grabbed = False

    def close(self) -> None:
        self.end()
        if self.x11 is not None:
            self.x11.close()
            self.x11 = None


# ----------------------------------------------------------------- processes

def follow_package(package: str) -> bool:
    from . import processes

    return bool(processes.find(package))


def status_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/lac-linux-{os.getuid()}"
    path = Path(base)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        path = Path(f"/tmp/lac-linux-{os.getuid()}")
        path.mkdir(parents=True, exist_ok=True)
    return path


def write_json(path: Path | None, data: dict) -> None:
    """Write a small status file. The UI reads it; a failure is not fatal."""
    if path is None:
        return
    temp = path.with_suffix(path.suffix + ".tmp")
    try:
        temp.write_text(json.dumps(data, sort_keys=True))
        temp.replace(path)
    except OSError:
        pass


def take_lock() -> object | None:
    """One pad at a time. A second helper would make a second controller."""
    path = status_dir() / "pad.lock"
    try:
        handle = open(path, "w")
    except OSError:
        return None
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


# ------------------------------------------------------------------ main loop

def serve(pad: VirtualPad, mouse: MouseReader, keys: KeyboardReader | None,
          aim: Aim, package: str | None, verbose: bool = False, grace: float = 0.0,
          auto_capture: bool = True, status_file: Path | None = None,
          capture: Capture | None = None) -> None:
    """Feed the pad and own the pointer until the game or this helper stops.

    The pad is made before the game starts so the emulator sees it when it
    looks for controllers, and ``grace`` is how long it may wait for the game.
    """
    from . import gamestate

    follower = gamestate.Follower(package) if package else None
    capture = capture or Capture(verbose)
    running = True
    deadline = time.monotonic() + grace
    seen_game = not package
    mode = "game" if not follower else "unknown"
    playing = not follower
    scene = ""
    reason = "no game state yet"
    auto = auto_capture
    started = time.time()

    def stop(*_args):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    def write_status() -> None:
        write_json(status_file, {
            "pid": os.getpid(),
            "started": started,
            "game_running": seen_game,
            "mode": mode,
            "scene": scene,
            "reason": reason,
            "captured": capture.grabbed,
            "held": capture.held,
            "aiming": aiming,
            "capture_note": capture.reason,
            "auto": auto,
            "pad": str(pad.path) if pad.path else "",
            "mouse": str(mouse.node),
            "x11": bool(capture.x11),
        })

    aiming = False

    def release() -> None:
        nonlocal auto, aiming
        if capture.grabbed:
            capture.end()
        aiming = False
        pad.neutral()
        aim.reset()
        write_status()

    write_status()
    last_emit = 0.0
    retry_at = 0.0
    last_poll = time.monotonic()
    left_before = right_before = middle_before = False
    stick_sent = (0.0, 0.0)
    ticks = 0

    try:
        while running:
            now = time.monotonic()
            dt = now - last_poll
            last_poll = now

            state = mouse.poll()
            pressed = keys.poll() if keys is not None else set()

            if follower is not None:
                info = follower.poll()
                if info.mode != mode:
                    mode, scene, reason = info.mode, info.scene, info.reason
                    playing = mode == "game"
                    auto = auto_capture
                    if verbose:
                        print(f"game state: {mode} ({reason})", flush=True)
                    if mode != "game":
                        release()
            else:
                seen_game = True

            if TOGGLE_KEY in pressed:
                if capture.grabbed:
                    auto = False
                    release()
                    capture.reason = "released with F9"
                    if verbose:
                        print("F9: pointer freed", flush=True)
                else:
                    auto = True
                    if not capture.begin():
                        capture.reason = capture.reason or "could not capture"
                    if verbose:
                        print(f"F9: capture {'on' if capture.grabbed else 'off'}", flush=True)
                write_status()

            click = state.middle and not middle_before
            left_pressed = state.left and not left_before
            right_pressed = state.right and not right_before
            left_before, right_before, middle_before = state.left, state.right, state.middle

            if click and capture.grabbed:
                auto = False
                release()
                capture.reason = "released with the middle button"
                write_status()

            # Capture on its own when the player really is in the world. The
            # game window shows up a little after the scene loads, so retry.
            if (auto and mode == "game" and not capture.grabbed and seen_game
                    and now >= retry_at):
                if not capture.begin():
                    retry_at = now + 1.5
                    write_status()

            # A click inside the game window gets the mouse back after a release.
            if (not capture.grabbed and mode == "game" and left_pressed
                    and capture.x11 is not None):
                x, y, _mask = capture.x11.pointer()
                if capture.inside(x, y) and capture.begin():
                    auto = True
                    write_status()

            # The pad carries every game action, whether or not the pointer is
            # captured: a refused grab must not take the controls away.
            if playing:
                if state.dx or state.dy:
                    if dt > 0.2:
                        dt = 1 / 125
                    aim.add(state.dx, state.dy)
                if right_pressed:
                    aiming = not aiming
                pad.fire(state.left)
                pad.aim(aiming)
                if capture.grabbed:
                    capture.recentre()
            else:
                aiming = False
                if pad.fired or pad.aiming or stick_sent != (0.0, 0.0):
                    pad.neutral()
                    stick_sent = (0.0, 0.0)

            now = time.monotonic()
            if now - last_emit >= 0.008:
                last_emit = now
                x, y = aim.tick(dt)
                if playing:
                    if abs(x - stick_sent[0]) > 0.004 or abs(y - stick_sent[1]) > 0.004:
                        pad.right_stick(x, y)
                        stick_sent = (x, y)
                elif stick_sent != (0.0, 0.0):
                    pad.right_stick(0.0, 0.0)
                    stick_sent = (0.0, 0.0)
                ticks += 1
                if ticks % 30 == 0:
                    write_status()

            if package and not seen_game:
                if follow_package(package):
                    seen_game = True
                    if verbose:
                        print("game is running", flush=True)
                elif time.monotonic() > deadline:
                    print("the game did not start; stopping the pad", flush=True)
                    break
            elif package and not follow_package(package):
                print("game is not running; stopping the pad", flush=True)
                break
            time.sleep(0.002)
    finally:
        release()
        write_status()
        capture.close()


# --------------------------------------------------------------------- tests

def self_test() -> int:
    """Make the pad, move it, read it back from the kernel, then remove it."""
    pad = VirtualPad()
    pad.open()
    if pad.path is None:
        print("pad was created but no event node appeared")
        pad.close()
        return 1
    print("device:", pad.path)
    reader = None
    for _ in range(20):
        try:
            reader = EventReader(pad.path)
            break
        except PermissionError:
            time.sleep(0.05)
    if reader is None:
        print("the pad node is not readable yet")
        pad.close()
        return 1
    pad.right_stick(0.5, -0.25)
    pad.fire(True)
    pad.aim(True)
    time.sleep(0.1)
    seen = reader.events()
    reader.close()
    pad.close()
    print("events read back:", len(seen))
    if not seen:
        return 1
    print("ok")
    return 0


def main(argv: list[str]) -> int:
    sensitivity = 1.0
    invert = False
    verbose = False
    package = ""
    grace = 0.0
    test = False
    device = ""
    auto = True
    ready_file: Path | None = None
    status_file: Path | None = None
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg in ("-h", "--help"):
            print("usage: lac-gamepad [--sensitivity N] [--invert-y] [--verbose]\n"
                  "                   [--follow PACKAGE [--grace SECONDS]] [--device PATH]\n"
                  "                   [--ready-file PATH] [--status-file PATH]\n"
                  "                   [--no-auto-capture] [--test]\n\n"
                  "Creates a virtual DualShock 4. Mouse motion moves the right\n"
                  "stick; the left button fires (R2) and the right button turns aim\n"
                  "on and off (L2). In a game scene the pointer is captured in the\n"
                  "game window; F9 or the middle button frees it.")
            return 0
        elif arg == "--sensitivity" and args:
            sensitivity = float(args.pop(0))
        elif arg == "--invert-y":
            invert = True
        elif arg == "--verbose":
            verbose = True
        elif arg == "--follow" and args:
            package = args.pop(0)
        elif arg == "--grace" and args:
            grace = float(args.pop(0))
        elif arg == "--device" and args:
            device = args.pop(0)
        elif arg == "--ready-file" and args:
            ready_file = Path(args.pop(0))
        elif arg == "--status-file" and args:
            status_file = Path(args.pop(0))
        elif arg == "--no-auto-capture":
            auto = False
        elif arg == "--test":
            test = True
        else:
            print(f"unknown option: {arg}", file=sys.stderr)
            return 2
    if test:
        return self_test()

    lock = take_lock()
    if lock is None:
        print("another virtual pad is already running", file=sys.stderr)
        return 3

    nodes = [(Path(device), "given")] if device else mouse_devices()
    if not nodes:
        print("no mouse with relative motion was found", file=sys.stderr)
        return 1
    node, name = nodes[0]
    print(f"mouse: {node} ({name})", flush=True)
    pad = VirtualPad()
    pad.open()
    if pad.path is None:
        pad.close()
        print("the kernel did not create the pad", file=sys.stderr)
        return 1
    print(f"gamepad: {pad.path}", flush=True)

    keyboard = None
    keyboards = keyboard_devices()
    if keyboards:
        keyboard = KeyboardReader([node for node, _name in keyboards])
        print(f"keyboard: {keyboards[0][0]} ({keyboards[0][1]})", flush=True)
    mouse = MouseReader(node)
    write_json(ready_file, {"pad": str(pad.path), "mouse": str(node), "pid": os.getpid()})
    print("pad ready", flush=True)
    try:
        serve(pad, mouse, keyboard, Aim(sensitivity, invert), package or None, verbose,
              grace, auto, status_file)
    finally:
        mouse.close()
        if keyboard is not None:
            keyboard.close()
        pad.close()
        write_json(ready_file, {"pad": "", "pid": os.getpid()})
        try:
            lock.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
