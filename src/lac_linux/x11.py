"""The small part of X11 that the mouse capture needs.

The game window is an X11 window (bifrost-emu draws with SDL on X11 even in a
Wayland session, through XWayland). This module finds that window, reads the
pointer, and grabs the pointer with an invisible cursor while the player is in
the world. A grab with owner_events off sends every motion and button event to
us, so the game gets no touch drags from the desktop pointer, and the desktop
gets no clicks from the player.

The grab alone is not enough. bifrost-emu reads the pointer through XInput2
relative motion, and XInput2 raw events pass a pointer grab. So this module
also takes a device grab on every pointer device (`hold_pointer`), which the
X server honours for the device itself: the emulator sees no motion and no
button, and the game gets only the virtual pad. The device grab ends when the
process ends, so a crash cannot leave the mouse dead.

Only ctypes, libX11 and libXi are used; no extra package is needed.
"""

from __future__ import annotations

import ctypes
import ctypes.util

# X11 constants.
GRAB_MODE_ASYNC = 1
POINTER_MOTION_MASK = 1 << 6
BUTTON_PRESS_MASK = 1 << 2
BUTTON_RELEASE_MASK = 1 << 3
CURRENT_TIME = 0
IS_VIEWABLE = 1 << 1

WINDOW_HINTS = ("los angeles", "crime", "com.ma.lac", "bifrost")


def _load() -> ctypes.CDLL:
    name = ctypes.util.find_library("X11") or "libX11.so.6"
    return ctypes.CDLL(name)


class XColor(ctypes.Structure):
    _fields_ = [("pixel", ctypes.c_ulong), ("red", ctypes.c_ushort),
                ("green", ctypes.c_ushort), ("blue", ctypes.c_ushort),
                ("flags", ctypes.c_ubyte), ("pad", ctypes.c_ubyte)]


class XIDeviceInfo(ctypes.Structure):
    # XInput2 names the kind in `use`: 1 master pointer, 2 master keyboard,
    # 3 slave pointer, 4 slave keyboard, 5 floating slave.
    _fields_ = [("deviceid", ctypes.c_int), ("name", ctypes.c_void_p),
                ("use", ctypes.c_int), ("attachment", ctypes.c_int),
                ("enabled", ctypes.c_int), ("num_classes", ctypes.c_int),
                ("classes", ctypes.c_void_p)]


class XIEventMask(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("mask_len", ctypes.c_int),
                ("mask", ctypes.c_void_p)]


class XClassHint(ctypes.Structure):
    # Xlib allocates these; they must stay raw pointers so XFree gets the
    # address Xlib gave us, not the address of a Python bytes object.
    _fields_ = [("res_name", ctypes.c_void_p), ("res_class", ctypes.c_void_p)]


class X11:
    """A connection to the X display."""

    def __init__(self) -> None:
        self.lib = _load()
        self.lib.XOpenDisplay.restype = ctypes.c_void_p
        self.lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.lib.XDefaultRootWindow.restype = ctypes.c_ulong
        self.lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self.lib.XQueryTree.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_uint),
        ]
        self.lib.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                        ctypes.POINTER(ctypes.c_void_p)]
        self.lib.XInternAtom.restype = ctypes.c_ulong
        self.lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        self.lib.XGetWindowProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long,
            ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.lib.XGetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                           ctypes.POINTER(XClassHint)]
        self.lib.XGetGeometry.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
        ]
        self.lib.XTranslateCoordinates.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
        ]
        self.lib.XQueryPointer.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        self.lib.XGrabPointer.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint,
            ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        self.lib.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.lib.XWarpPointer.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
            ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_int,
            ctypes.c_int,
        ]
        self.lib.XCreateBitmapFromData.restype = ctypes.c_ulong
        self.lib.XCreateBitmapFromData.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p,
            ctypes.c_uint, ctypes.c_uint,
        ]
        self.lib.XCreatePixmapCursor.restype = ctypes.c_ulong
        self.lib.XCreatePixmapCursor.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.POINTER(XColor), ctypes.POINTER(XColor),
            ctypes.c_uint, ctypes.c_uint,
        ]
        self.lib.XFree.argtypes = [ctypes.c_void_p]
        self.lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.display = self.lib.XOpenDisplay(None)
        if not self.display:
            raise OSError("no X display")
        self.root = self.lib.XDefaultRootWindow(self.display)
        self._net_wm_name = self.lib.XInternAtom(self.display, b"_NET_WM_NAME", 0)
        self._blank = 0
        self._held: list[int] = []
        self.xi = None
        self._load_xi()

    def _load_xi(self) -> None:
        try:
            name = ctypes.util.find_library("Xi") or "libXi.so.6"
            self.xi = ctypes.CDLL(name)
        except OSError:
            self.xi = None
            return
        self.xi.XIQueryVersion.argtypes = [ctypes.c_void_p,
                                           ctypes.POINTER(ctypes.c_int),
                                           ctypes.POINTER(ctypes.c_int)]
        major, minor = ctypes.c_int(2), ctypes.c_int(2)
        if self.xi.XIQueryVersion(self.display, ctypes.byref(major),
                                  ctypes.byref(minor)) != 0:
            self.xi = None
            return
        self.xi.XIQueryDevice.restype = ctypes.POINTER(XIDeviceInfo)
        self.xi.XIQueryDevice.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                          ctypes.POINTER(ctypes.c_int)]
        self.lib.XFree.argtypes = [ctypes.c_void_p]
        self.xi.XIGrabDevice.restype = ctypes.c_int
        self.xi.XIGrabDevice.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(XIEventMask),
        ]
        self.xi.XIUngrabDevice.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                           ctypes.c_ulong]

    def pointer_devices(self) -> list[tuple[int, str]]:
        """Every XInput device that can move the pointer."""
        if self.xi is None:
            return []
        count = ctypes.c_int(0)
        items = self.xi.XIQueryDevice(self.display, 0, ctypes.byref(count))  # XIAllDevices
        if not items:
            return []
        found: list[tuple[int, str]] = []
        try:
            for index in range(count.value):
                info = items[index]
                if info.use not in (1, 3):  # MasterPointer, SlavePointer
                    continue
                name = ctypes.string_at(info.name).decode("utf-8", "replace") if info.name else ""
                found.append((info.deviceid, name))
        finally:
            self.lib.XFree(items)
        return found

    # -- devices ---------------------------------------------------------

    def hold_pointer(self) -> int:
        """Take every pointer device away from the other clients.

        An empty event mask on the grab is the same thing `xinput disable` does:
        the device reports to nobody until it is released.
        """
        if self.xi is None or self._held:
            return len(self._held)
        for device, name in self.pointer_devices():
            if "xtest" in name.lower():
                continue  # keep the test device, other tools need it
            mask = XIEventMask(device, 0, None)
            if self.xi.XIGrabDevice(self.display, device, self.root, CURRENT_TIME,
                                    0, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, 0,
                                    ctypes.byref(mask)) == 0:
                self._held.append(device)
        self.lib.XSync(self.display, 0)
        return len(self._held)

    def let_go_pointer(self) -> None:
        if self.xi is None or not self._held:
            return
        for device in self._held:
            self.xi.XIUngrabDevice(self.display, device, CURRENT_TIME)
        self._held.clear()
        self.lib.XSync(self.display, 0)

    # -- windows ---------------------------------------------------------

    def _children(self, window: int) -> list[int]:
        root = ctypes.c_ulong()
        parent = ctypes.c_ulong()
        items = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_uint()
        if not self.lib.XQueryTree(self.display, window, ctypes.byref(root),
                                   ctypes.byref(parent), ctypes.byref(items),
                                   ctypes.byref(count)):
            return []
        try:
            return [items[index] for index in range(count.value)]
        finally:
            if items:
                self.lib.XFree(items)

    def name(self, window: int) -> str:
        net = self._net_name(window)
        if net:
            return net
        value = ctypes.c_void_p()
        if self.lib.XFetchName(self.display, window, ctypes.byref(value)) and value.value:
            try:
                return ctypes.string_at(value).decode("utf-8", "replace")
            finally:
                self.lib.XFree(value)
        return ""

    def _net_name(self, window: int) -> str:
        """_NET_WM_NAME is where most modern toolkits keep the title."""
        kind = ctypes.c_ulong()
        size = ctypes.c_int()
        count = ctypes.c_ulong()
        rest = ctypes.c_ulong()
        data = ctypes.c_void_p()
        status = self.lib.XGetWindowProperty(
            self.display, window, self._net_wm_name, 0, 256, 0, 0,
            ctypes.byref(kind), ctypes.byref(size), ctypes.byref(count),
            ctypes.byref(rest), ctypes.byref(data))
        if status != 0 or not data.value:
            return ""
        try:
            return ctypes.string_at(data, min(count.value, 512)).decode("utf-8", "replace")
        finally:
            self.lib.XFree(data)

    def window_class(self, window: int) -> str:
        hint = XClassHint()
        if self.lib.XGetClassHint(self.display, window, ctypes.byref(hint)):
            try:
                raw = ctypes.string_at(hint.res_class) if hint.res_class else b""
                return raw.decode("utf-8", "replace")
            finally:
                if hint.res_name:
                    self.lib.XFree(hint.res_name)
                if hint.res_class:
                    self.lib.XFree(hint.res_class)
        return ""

    def geometry(self, window: int) -> tuple[int, int, int, int] | None:
        root = ctypes.c_ulong()
        x = ctypes.c_int()
        y = ctypes.c_int()
        width = ctypes.c_uint()
        height = ctypes.c_uint()
        border = ctypes.c_uint()
        depth = ctypes.c_uint()
        if not self.lib.XGetGeometry(self.display, window, ctypes.byref(root),
                                     ctypes.byref(x), ctypes.byref(y),
                                     ctypes.byref(width), ctypes.byref(height),
                                     ctypes.byref(border), ctypes.byref(depth)):
            return None
        if width.value < 16 or height.value < 16:
            return None
        screen_x = ctypes.c_int()
        screen_y = ctypes.c_int()
        child = ctypes.c_ulong()
        self.lib.XTranslateCoordinates(self.display, window, self.root, 0, 0,
                                       ctypes.byref(screen_x), ctypes.byref(screen_y),
                                       ctypes.byref(child))
        return (screen_x.value, screen_y.value, width.value, height.value)

    def find_game_window(self) -> tuple[int, tuple[int, int, int, int]] | None:
        """The largest visible window whose name or class looks like the game."""
        best: tuple[int, tuple[int, int, int, int]] | None = None
        pending = [self.root]
        seen = 0
        while pending and seen < 400:
            window = pending.pop()
            seen += 1
            pending.extend(self._children(window))
            title = self.name(window).lower()
            klass = self.window_class(window).lower()
            haystack = f"{title} {klass}"
            if not any(hint in haystack for hint in WINDOW_HINTS):
                continue
            rect = self.geometry(window)
            if rect is None:
                continue
            if best is None or rect[2] * rect[3] > best[1][2] * best[1][3]:
                best = (window, rect)
        return best

    # -- pointer ---------------------------------------------------------

    def pointer(self) -> tuple[int, int, int]:
        root = ctypes.c_ulong()
        child = ctypes.c_ulong()
        root_x = ctypes.c_int()
        root_y = ctypes.c_int()
        win_x = ctypes.c_int()
        win_y = ctypes.c_int()
        mask = ctypes.c_uint()
        self.lib.XQueryPointer(self.display, self.root, ctypes.byref(root),
                               ctypes.byref(child), ctypes.byref(root_x),
                               ctypes.byref(root_y), ctypes.byref(win_x),
                               ctypes.byref(win_y), ctypes.byref(mask))
        return root_x.value, root_y.value, mask.value

    def _blank_cursor(self) -> int:
        if self._blank:
            return self._blank
        data = ctypes.create_string_buffer(b"\x00", 1)
        pixmap = self.lib.XCreateBitmapFromData(self.display, self.root, data, 1, 1)
        black = XColor()
        white = XColor(0, 0xFFFF, 0xFFFF, 0xFFFF, 0, 0)
        self._blank = self.lib.XCreatePixmapCursor(self.display, pixmap, pixmap,
                                                   ctypes.byref(black),
                                                   ctypes.byref(white), 0, 0)
        return self._blank

    def grab(self, window: int) -> bool:
        mask = POINTER_MOTION_MASK | BUTTON_PRESS_MASK | BUTTON_RELEASE_MASK
        result = self.lib.XGrabPointer(self.display, window, 0, mask,
                                       GRAB_MODE_ASYNC, GRAB_MODE_ASYNC,
                                       window, self._blank_cursor(), CURRENT_TIME)
        self.lib.XSync(self.display, 0)
        return result == 0

    def release(self) -> None:
        self.lib.XUngrabPointer(self.display, CURRENT_TIME)
        self.lib.XSync(self.display, 0)

    def warp(self, x: int, y: int) -> None:
        self.lib.XWarpPointer(self.display, 0, self.root, 0, 0, 0, 0, x, y)
        self.lib.XSync(self.display, 0)

    def close(self) -> None:
        if self.display:
            self.let_go_pointer()
            self.release()
            self.lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
            self.lib.XCloseDisplay(self.display)
            self.display = None


def available() -> bool:
    try:
        client = X11()
    except (OSError, AttributeError):
        return False
    client.close()
    return True


def find_game_window() -> tuple[int, tuple[int, int, int, int]] | None:
    try:
        client = X11()
    except OSError:
        return None
    try:
        return client.find_game_window()
    finally:
        client.close()


def main(argv: list[str]) -> int:
    client = X11()
    try:
        found = client.find_game_window()
        if found is None:
            print("no game window found")
            return 1
        window, rect = found
        print(f"window 0x{window:x} at {rect}")
        print("name:", client.name(window))
        print("class:", client.window_class(window))
        print("pointer:", client.pointer())
        print("pointer devices:", client.pointer_devices())
        held = client.hold_pointer()
        print(f"held {held} pointer device(s)")
        client.let_go_pointer()
        print("released")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
