"""Follow the game's own log to know when the player is really in the world.

The game runs under bifrost-emu, and the emulator copies the app's Unity log
to the session folder. The game writes a few useful lines there:

  [NetworkManager] Server scene changed: Island
  [NetworkManager] Client scene changed.
  [PlayerControl] Uazir Respawned.
  [Editor] Spawn more cars by typing "/summon king" on chat.
  APP_PAUSED / APP_STOPPED

The scene name is the useful part. BeforeMenu is the title screen, the
editor scenes carry "Editor" in the name, and a normal world scene such as
Island means the player is in the game. Menus drawn over the world (pause,
phone, map) keep the same scene, so the reader stays on "game" there and the
player frees the pointer with the pad hotkey instead.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import processes

SCENE_LINE = re.compile(r"\[NetworkManager\] (?:Server|Client) scene changed:?\s*(.*)$")
SPAWN_LINE = re.compile(r"\[PlayerControl\] .* Respawning|\[PlayerControl\] .*Respawned")
EDITOR_LINE = re.compile(r"\[Editor[^\]]*\]|EditorMenu|EditorMap|EditorChunk")
PAUSE_LINE = re.compile(r"APP_(?:PAUSED|STOPPED|SURFACE_DESTROYED|HOST_CLOSED)")

# Scene names that mean "not playing".
MENU_SCENES = {"", "beforemenu", "menu", "mainmenu", "loading", "splash"}


@dataclass
class State:
    """What the game looks like right now."""

    mode: str = "unknown"   # unknown, menu, editor, game
    scene: str = ""
    reason: str = ""
    updated: float = 0.0
    running: bool = False


@dataclass
class Follower:
    """Reads new lines from the newest session log for one package."""

    package: str
    _path: Path | None = None
    _offset: int = 0
    _buffer: str = ""
    _state: State = field(default_factory=State)

    def _attach(self, path: Path) -> None:
        self._path = path
        # Old launches stay on disk; the newest log is the one that matters.
        self._offset = path.stat().st_size
        self._buffer = ""

    def poll(self) -> State:
        path = processes.log_path(self.package)
        self._state.running = processes.is_running(self.package)
        if path is None:
            self._state.mode = "unknown"
            self._state.reason = "no session log"
            return self._state
        if self._path != path or not path.exists():
            self._attach(path)
        try:
            size = path.stat().st_size
            if size < self._offset:
                self._offset = 0
            with open(path, "rb") as handle:
                handle.seek(self._offset)
                data = handle.read()
                self._offset = handle.tell()
        except OSError:
            return self._state
        if not data:
            return self._state
        text = self._buffer + data.decode("utf-8", "replace")
        lines = text.split("\n")
        self._buffer = lines.pop()[-4000:]
        for line in lines:
            self._line(line)
        return self._state

    def _line(self, line: str) -> None:
        if " I Unity   : " in line:
            message = line.split(" I Unity   : ", 1)[1].strip()
        else:
            message = line.strip()

        match = SCENE_LINE.search(message)
        if match:
            name = match.group(1).strip().strip(".")
            self._state.scene = name
            low = name.lower()
            if not name:
                # The client line carries no name; a world is loading.
                self._set("game", "client scene changed")
                return
            if "editor" in low:
                self._set("editor", f"scene {name or 'unnamed'} is the editor")
            elif low in MENU_SCENES:
                self._set("menu", f"scene {name or 'unnamed'} is a menu")
            else:
                self._set("game", f"scene {name or 'unnamed'}")
            return
        if SPAWN_LINE.search(message):
            if self._state.mode == "editor" or "editor" in self._state.scene.lower():
                self._set("editor", "player spawned in the editor")
            else:
                self._set("game", "player spawned")
            return
        if EDITOR_LINE.search(message):
            self._set("editor", "the game logged editor activity")
            return
        if PAUSE_LINE.search(line):
            self._set("menu", "the app went to the background")

    def _set(self, mode: str, reason: str) -> None:
        self._state.mode = mode
        self._state.reason = reason
        self._state.updated = time.monotonic()


def read(package: str) -> State:
    return Follower(package).poll()


def main(argv: list[str]) -> int:
    """Print the state once (or follow it) for debugging."""
    import sys
    import time

    package = argv[0] if argv else "com.MA.LAC"
    follower = Follower(package)
    for _ in range(1):
        state = follower.poll()
        print(f"mode={state.mode} scene={state.scene!r} running={state.running} reason={state.reason}")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
