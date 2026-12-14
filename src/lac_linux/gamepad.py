"""A virtual gamepad so mouse and keyboard can drive the game.

The game's InputManager has a real pad layout: left stick on axes 0 and 1,
right stick on 2 and 3, d-pad on 4 and 5, L2 and R2 on 6 and 7, and the
PlayStation buttons. bifrost-emu turns the host mouse into a touchscreen
finger, so the game's own "Mouse X" axis never moves. A virtual pad does
move it, because Android gets a controller instead of a touch.

This module makes a uinput device ("Wireless Controller") and feeds it:
mouse motion becomes right-stick deflection, the left button is R2 (fire)
and the right button is L2 (aim, held while pressed).
"""

from __future__ import annotations

import ctypes
import fcntl
import glob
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

BUS_USB = 0x03
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
EVIOCGNAME = 0x80004506

DEVICE_NAME = "Wireless Controller"
VENDOR, PRODUCT = 0x054C, 0x05C4  # Sony, DualShock 4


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
        for axis in self.AXES:
            if axis in (ABS_Z, ABS_RZ):
                device.absmin[axis] = 0
                device.absmax[axis] = 255
        os.write(self.fd, bytes(device))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        self.path = self._find()

    def _find(self) -> Path | None:
        for _ in range(20):
            for sysname in glob.glob("/sys/class/input/event*/device/name"):
                try:
                    if Path(sysname).read_text().strip() != self.name:
                        continue
                except OSError:
                    continue
                node = Path("/dev/input") / Path(sysname).parent.parent.name
                if node.exists():
                    return node
            time.sleep(0.05)
        return None

    def _emit(self, kind: int, code: int, value: int) -> None:
        if self.fd < 0:
            return
        now = time.time()
        packed = struct.pack("llHHi", int(now), int((now % 1) * 1_000_000), kind, code, value)
        os.write(self.fd, packed)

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

    def close(self) -> None:
        if self.fd >= 0:
            try:
                fcntl.ioctl(self.fd, UI_DEV_DESTROY)
            finally:
                os.close(self.fd)
                self.fd = -1


# ---------------------------------------------------------------- mouse input

def _device_name(path: Path) -> str:
    try:
        with open(path / "device" / "name") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _has_relative_axes(path: Path) -> bool:
    try:
        caps = (path / "device" / "capabilities" / "rel").read_text().strip()
        mask = int(caps, 16) if caps else 0
    except (OSError, ValueError):
        return False
    return bool(mask & (1 << REL_X)) and bool(mask & (1 << REL_Y))


def mouse_devices() -> list[tuple[Path, str]]:
    """Event nodes that report relative motion, best first."""
    found: list[tuple[Path, str]] = []
    for sysdir in glob.glob("/sys/class/input/event*"):
        if not _has_relative_axes(Path(sysdir)):
            continue
        name = _device_name(Path(sysdir))
        if name == DEVICE_NAME:
            continue
        node = Path("/dev/input") / Path(sysdir).name
        if node.exists():
            found.append((node, name))
    found.sort(key=lambda item: 0 if "mouse" in item[1].lower() else 1)
    return found


@dataclass
class MouseState:
    last_x: int
    last_y: int
    motion_at: float


class MouseReader:
    """Reads relative motion from a mouse node without a library."""

    def __init__(self, node: Path):
        self.node = node
        self.fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)

    def read(self) -> tuple[int, int, bool, bool]:
        dx = dy = 0
        left = right = False
        while True:
            try:
                data = os.read(self.fd, 24 * 32)
            except BlockingIOError:
                break
            if not data:
                break
            for offset in range(0, len(data) - 23, 24):
                _sec, _usec, kind, code, value = struct.unpack_from("llHHi", data, offset)
                if kind == EV_REL:
                    if code == REL_X:
                        dx += value
                    elif code == REL_Y:
                        dy += value
                elif kind == EV_KEY:
                    if code == BTN_LEFT:
                        left = value != 0
                    elif code == BTN_RIGHT:
                        right = value != 0
        return dx, dy, left, right

    def close(self) -> None:
        os.close(self.fd)


class Aim:
    """Turn mouse motion into right-stick deflection that decays to centre."""

    def __init__(self, sensitivity: float = 1.0, decay: float = 0.80,
                 invert_y: bool = False):
        self.sensitivity = sensitivity
        self.decay = decay
        self.invert_y = invert_y
        self.x = 0.0
        self.y = 0.0

    def add(self, dx: int, dy: int) -> tuple[float, float]:
        scale = self.sensitivity / 12.0
        self.x += dx * scale
        self.y += dy * scale
        if self.invert_y:
            self.y = -self.y
        self.x = max(-1.0, min(1.0, self.x))
        self.y = max(-1.0, min(1.0, self.y))
        return self.x, self.y

    def tick(self) -> tuple[float, float]:
        self.x *= self.decay
        self.y *= self.decay
        if abs(self.x) < 0.01:
            self.x = 0.0
        if abs(self.y) < 0.01:
            self.y = 0.0
        return self.x, self.y


def follow_package(package: str) -> bool:
    from . import processes

    return bool(processes.find(package))


def serve(pad: VirtualPad, reader: MouseReader, aim: Aim, package: str | None,
          verbose: bool = False, grace: float = 0.0) -> None:
    """Feed the pad until the game stops.

    The pad is made before the game starts so the emulator sees it when it
    looks for controllers. ``grace`` is how long it may wait for the game to
    appear before it gives up.
    """
    running = True
    deadline = time.monotonic() + grace
    seen_game = not package

    def stop(*_args):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    held_left = held_right = False
    last_tick = time.monotonic()
    while running:
        dx, dy, left, right = reader.read()
        if dx or dy:
            aim.add(dx, dy)
            if verbose:
                print(f"mouse {dx:+d} {dy:+d} -> stick {aim.x:+.2f} {aim.y:+.2f}", flush=True)
        if left != held_left:
            held_left = left
            pad.button(BTN_TR, left)
            pad.trigger(ABS_RZ, 255 if left else 0)
            if verbose:
                print("fire", "down" if left else "up", flush=True)
        if right != held_right:
            held_right = right
            pad.button(BTN_TL, right)
            pad.trigger(ABS_Z, 255 if right else 0)
            if verbose:
                print("aim", "down" if right else "up", flush=True)
        now = time.monotonic()
        if now - last_tick >= 0.008:
            last_tick = now
            x, y = aim.tick()
            pad.right_stick(x, y)
        if package and not seen_game:
            if follow_package(package):
                seen_game = True
            elif time.monotonic() > deadline:
                print("the game did not start; stopping the pad", flush=True)
                break
        elif package and not follow_package(package):
            print("game is not running; stopping the pad", flush=True)
            break
        time.sleep(0.002)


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
            reader = MouseReader(pad.path)
            break
        except PermissionError:
            time.sleep(0.05)
    if reader is None:
        print("the pad node is not readable yet")
        pad.close()
        return 1
    pad.right_stick(0.5, -0.25)
    pad.trigger(ABS_RZ, 200)
    pad.button(BTN_TR, True)
    time.sleep(0.1)
    seen = []
    try:
        data = os.read(reader.fd, 24 * 20)
    except BlockingIOError:
        data = b""
    for offset in range(0, len(data) - 23, 24):
        _s, _u, kind, code, value = struct.unpack_from("llHHi", data, offset)
        seen.append((kind, code, value))
    reader.close()
    pad.close()
    print("events read back:", seen)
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
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg in ("-h", "--help"):
            print("usage: lac-gamepad [--sensitivity N] [--invert-y] [--verbose]\n"
                  "                   [--follow PACKAGE [--grace SECONDS]] [--device PATH]\n"
                  "                   [--test]\n\n"
                  "Creates a virtual DualShock 4. Mouse motion moves the right\n"
                  "stick; the left button is R2 (fire) and the right button is L2\n"
                  "(aim, held down). With --follow the pad stops when the package\n"
                  "stops running.")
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
        elif arg == "--test":
            test = True
        else:
            print(f"unknown option: {arg}", file=sys.stderr)
            return 2
    if test:
        return self_test()

    nodes = [(Path(device), "given")] if device else mouse_devices()
    if not nodes:
        print("no mouse with relative motion was found", file=sys.stderr)
        return 1
    node, name = nodes[0]
    print(f"mouse: {node} ({name})")
    pad = VirtualPad()
    pad.open()
    if pad.path is None:
        pad.close()
        print("the kernel did not create the pad", file=sys.stderr)
        return 1
    print(f"gamepad: {pad.path}")
    reader = MouseReader(node)
    try:
        serve(pad, reader, Aim(sensitivity, 0.80, invert), package or None, verbose, grace)
    finally:
        reader.close()
        pad.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
