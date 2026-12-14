"""Pick a runtime for a game and report honestly what can run."""

from __future__ import annotations

import os
import platform
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from . import storage

from .library import Game

HOST_ABI = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "arm64",
    "arm64": "arm64",
    "armv7l": "arm",
}


@dataclass
class Backend:
    id: str
    name: str
    available: bool
    reason: str


def host_abi() -> str:
    return HOST_ABI.get(platform.machine().lower(), platform.machine().lower())


def native_binary() -> str:
    for name in ("lac-runtime", "lac_runtime"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def translator_binary() -> str:
    """A user-mode ARM64 translator that runs APKs on x86_64 Linux.

    A desktop launch rarely has ~/.local/bin in PATH, so the known install
    locations are checked too.
    """
    for name in ("bifrost-emu", "bifrost"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (Path.home() / ".local" / "bin" / "bifrost-emu",
                      Path("/usr/local/bin/bifrost-emu"),
                      Path("/usr/bin/bifrost-emu")):
        if candidate.is_file():
            return str(candidate)
    return ""


def package_file(game: Game) -> str:
    """An APK or XAPK the translator can install. Uses the source if needed."""
    files = game.dir / "files"
    if files.is_dir():
        for pattern in ("*.apk", "*.xapk"):
            for candidate in sorted(files.glob(pattern)):
                return str(candidate)
    source = Path(game.source) if game.source else None
    if source and source.is_file():
        return str(source)
    return ""


def native_possible(game: Game) -> bool:
    return host_abi() in game.abis and bool(native_binary())


def backends(game: Game) -> list[Backend]:
    host = host_abi()
    waydroid = shutil.which("waydroid")
    native = native_binary()
    translator = translator_binary()

    if host in game.abis:
        native_reason = "Native loader found." if native else "No native loader built yet."
    else:
        native_reason = (
            f"This build has {', '.join(game.abis) or 'no'} libraries; "
            f"your machine is {host}. Native loading needs matching code."
        )

    if translator:
        translator_reason = "bifrost-emu found. Launch starts the installed app."
    else:
        translator_reason = ("bifrost-emu is not installed. It runs ARM64 APKs on x86-64 "
                             "Linux with no Android container.")

    return [
        Backend("native", "Native", native_possible(game), native_reason),
        Backend("translator", "ARM64 translator", bool(translator) and bool(package_file(game)),
                translator_reason),
        Backend(
            "waydroid",
            "Waydroid",
            bool(waydroid),
            "Android container found." if waydroid else "Waydroid is not installed.",
        ),
    ]


def recommend(game: Game) -> Backend:
    for backend in backends(game):
        if backend.available:
            return backend
    return backends(game)[0]


def gamemode_binary() -> str:
    for name in ("gamemoderun",):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (Path("/usr/games/gamemoderun"), Path("/usr/bin/gamemoderun")):
        if candidate.is_file():
            return str(candidate)
    return ""


def asgard_binary() -> str:
    found = shutil.which("asgard")
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / "asgard",
                      Path("/usr/local/bin/asgard"),
                      Path("/usr/bin/asgard")):
        if candidate.is_file():
            return str(candidate)
    return ""


def launch_env(backend: Backend, game: Game | None = None) -> dict[str, str]:
    """Environment a backend needs.

    bifrost-emu's Wayland path faults inside the host eglInitialize on Mesa;
    its X11 path renders. So the X11 driver is picked when an X display is
    present. The game window still shows in the desktop session.
    """
    env: dict[str, str] = {}
    if backend.id == "translator" and os.environ.get("DISPLAY"):
        env.update({"SDL_VIDEODRIVER": "x11", "EGL_PLATFORM": "x11"})
    if backend.id == "translator" and game is not None:
        from .inputmap import settings_merged

        settings = settings_merged(game.settings)
        resolution = str(settings.get("resolution", "540"))
        if resolution:
            env["BIFROST_ANDROID_RESOLUTION"] = resolution
        if settings.get("gamepad"):
            # Keep Start and Select for the game and never swap the pad for
            # the emulator's touch cursor: the pad is the whole input path.
            env["BIFROST_ANDROID_CONTROLLER"] = "gamepad"
    return env


@dataclass
class PadCommand:
    """The virtual pad helper, with the files the window waits on."""

    command: list[str]
    env: dict[str, str]
    ready: Path
    status: Path


def gamepad_command(game: Game) -> PadCommand | None:
    """The virtual pad helper, when the setting asks for it.

    bifrost-emu hands the game a touchscreen, so the game's mouse axis stays
    still. The pad gives it a right stick instead. Only Linux input is used,
    so the helper runs beside any backend.
    """
    from . import gamepad
    from .inputmap import settings_merged

    settings = settings_merged(game.settings)
    if not settings.get("gamepad"):
        return None
    root = Path(__file__).resolve().parents[2]
    folder = gamepad.status_dir()
    ready = folder / f"{game.package}.pad-ready.json"
    status = folder / f"{game.package}.pad-status.json"
    args = ["--sensitivity", str(settings.get("gamepad_sensitivity", 1.0)),
            "--follow", game.package, "--grace", "120",
            "--ready-file", str(ready), "--status-file", str(status)]
    if settings.get("invert_y"):
        args.append("--invert-y")
    if not settings.get("capture_mouse", True):
        args.append("--no-auto-capture")
    env = {}
    source = root / "src"
    if source.is_dir():
        env["PYTHONPATH"] = str(source)
    return PadCommand([sys.executable, "-m", "lac_linux.gamepad", *args], env, ready, status)


def pad_status(game: Game) -> dict:
    """The last state the pad helper wrote, for the game page."""
    import json

    from . import gamepad

    path = gamepad.status_dir() / f"{game.package}.pad-status.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def prepare(backend: Backend, game: Game) -> str:
    """Work to do before launching. Returns a short status line."""
    if backend.id == "native":
        from .library import extract_libs

        folder = extract_libs(game)
        if folder is None:
            return "No base APK to read libraries from; extract the game files first."
        count = len(list(folder.glob("*.so")))
        return f"{count} libraries unpacked for the native loader."
    if backend.id == "translator":
        results = storage.place_obbs(game)
        if not results:
            return "No OBB found; the game may wait at a black screen."
        count = len({item["target"] for item in results})
        return f"OBB ready in {count} place{'s' if count != 1 else ''}."
    return ""


def launch_command(backend: Backend, game: Game) -> list[str] | None:
    if backend.id == "native" and backend.available:
        from .library import extract_libs

        folder = extract_libs(game)
        apk = package_file(game)
        if folder is None or not apk:
            return None
        command = [native_binary(), "--apk", apk, "--libdir", str(folder)]
        if host_abi() == "arm64":
            command.append("--jni")
        return command
    if backend.id == "translator" and backend.available:
        emulator = asgard_binary() if storage.bifrost_obb_dir(game.package).parent.parent.parent.parent.parent.parent.is_dir() else ""
        command = ([emulator, "run", game.package] if emulator
                   else [translator_binary(), package_file(game)])
        gamemode = gamemode_binary()
        if gamemode:
            return [gamemode, *command]
        return command
    if backend.id == "waydroid" and backend.available:
        return ["waydroid", "app", "launch", game.package]
    return None
