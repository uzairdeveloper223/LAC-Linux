"""Find out whether a game is running, and stop it.

The game runs under bifrost-emu, so the process that matters is asgard's
Android process for the package, or the emulator that hosts it. /proc gives
everything needed without a dependency.
"""

from __future__ import annotations

import os
import signal
import time
from dataclasses import dataclass
from pathlib import Path

CLK_TCK = os.sysconf("SC_CLK_TCK")


@dataclass(frozen=True)
class GameProcess:
    pid: int
    name: str
    cmdline: str
    rss_kb: int
    cpu_seconds: float

    @property
    def memory(self) -> str:
        if self.rss_kb >= 1024 * 1024:
            return f"{self.rss_kb / 1024 / 1024:.1f} GB"
        return f"{self.rss_kb // 1024} MB"

    def summary(self) -> str:
        return f"PID {self.pid} · {self.memory} · {self.cpu_seconds:.0f}s CPU"


def _read(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def _proc(pid: int, package: str) -> GameProcess | None:
    base = f"/proc/{pid}"
    raw = _read(f"{base}/cmdline")
    if not raw:
        return None
    args = [part for part in raw.split("\0") if part]
    cmdline = " ".join(args)
    name = _read(f"{base}/comm").strip()
    if not name:
        name = Path(args[0]).name if args else str(pid)

    haystack = f"{name} {cmdline}"
    if package not in haystack:
        return None
    # Our own window and helper scripts mention the package in their arguments.
    if pid == os.getpid() or "lac_linux" in cmdline or "lac-linux" in cmdline:
        return None
    # A shell that started the emulator also carries the package name.
    if name in {"bash", "sh", "dash", "zsh", "fish", "env"}:
        return None
    if "bifrost" in cmdline and "asgard" not in cmdline and package not in name:
        # An installer or updater process is not the running game.
        return None

    stat = _read(f"{base}/stat")
    if stat:
        fields = stat.rsplit(") ", 1)[-1].split()
        if fields and fields[0] in {"Z", "X"}:
            return None
    rss_kb = 0
    status = _read(f"{base}/status")
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                rss_kb = int(parts[1])
            break
    cpu = 0.0
    if stat:
        fields = stat.rsplit(") ", 1)[-1].split()
        # After the ")" the first field is state, so utime is field 13 here.
        if len(fields) > 13:
            try:
                cpu = (int(fields[11]) + int(fields[12])) / CLK_TCK
            except ValueError:
                cpu = 0.0
    return GameProcess(pid=pid, name=name, cmdline=cmdline, rss_kb=rss_kb, cpu_seconds=cpu)


def find(package: str) -> list[GameProcess]:
    """Every live process that belongs to this game, oldest first."""
    found: list[GameProcess] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            item = _proc(int(entry.name), package)
        except OSError:
            continue
        if item is not None:
            found.append(item)
    return sorted(found, key=lambda item: item.pid)


def is_running(package: str) -> bool:
    return bool(find(package))


def describe(package: str, items: list[GameProcess] | None = None) -> str:
    if items is None:
        items = find(package)
    if not items:
        return "Not running"
    main = max(items, key=lambda item: item.rss_kb)
    extra = len(items) - 1
    text = f"Running · {main.summary()}"
    if extra > 0:
        text += f" · {extra} more process{'es' if extra != 1 else ''}"
    return text


def session_dir(package: str) -> Path | None:
    """The newest bifrost-emu session folder for the game, if there is one."""
    root = (Path.home() / ".local" / "share" / "bifrost" / "android" / package
            / "managed" / "sessions")
    if not root.is_dir():
        return None
    dirs = [entry for entry in root.iterdir() if entry.is_dir()]
    return max(dirs, key=lambda entry: entry.stat().st_mtime) if dirs else None


def log_path(package: str) -> Path | None:
    folder = session_dir(package)
    if folder is None:
        return None
    log = folder / "stdout.log"
    return log if log.is_file() else None


def stop(package: str, wait: float = 8.0) -> int:
    """Ask the game to quit, then force it. Returns how many it signalled."""
    items = find(package)
    if not items:
        return 0
    for item in items:
        try:
            os.kill(item.pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not find(package):
            return len(items)
        time.sleep(0.2)
    for item in find(package):
        try:
            os.kill(item.pid, signal.SIGKILL)
        except ProcessLookupError:
            continue
    return len(items)
