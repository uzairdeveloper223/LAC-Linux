"""Game library: import an XAPK and read back what we found in it."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(os.environ.get("LAC_DATA_DIR", "")) if os.environ.get("LAC_DATA_DIR") else (
    Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "lac-linux"
)
GAMES_DIR = DATA_DIR / "games"

# Android ABI folder -> normalised name used by the launcher.
ABI_DIRS = {
    "arm64-v8a": "arm64",
    "armeabi-v7a": "arm",
    "x86": "x86",
    "x86_64": "x86_64",
}


@dataclass
class Game:
    package: str
    name: str
    version: str = ""
    version_code: str = ""
    source: str = ""
    abis: list[str] = field(default_factory=list)
    engine: str = "Unknown"
    graphics: str = "Unknown"
    size: int = 0
    icon: str = ""
    expansions: list = field(default_factory=list)
    splits: list = field(default_factory=list)
    game_input: dict = field(default_factory=dict)
    settings: dict = field(default_factory=dict)

    @property
    def dir(self) -> Path:
        return GAMES_DIR / self.package

    @property
    def icon_path(self) -> Path:
        return Path(self.icon) if self.icon else Path()

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {
            "package": self.package,
            "name": self.name,
            "version": self.version,
            "version_code": self.version_code,
            "source": self.source,
            "abis": self.abis,
            "engine": self.engine,
            "graphics": self.graphics,
            "size": self.size,
            "icon": self.icon,
            "expansions": self.expansions,
            "splits": self.splits,
            "input": self.game_input,
            "settings": self.settings,
        }
        (self.dir / "game.json").write_text(json.dumps(data, indent=2))

    @classmethod
    def load(cls, game_dir: Path) -> "Game" | None:
        try:
            data = json.loads((game_dir / "game.json").read_text())
        except (OSError, ValueError):
            return None
        return cls(
            package=data.get("package", game_dir.name),
            name=data.get("name", game_dir.name),
            version=data.get("version", ""),
            version_code=data.get("version_code", ""),
            source=data.get("source", ""),
            abis=data.get("abis", []),
            engine=data.get("engine", "Unknown"),
            graphics=data.get("graphics", "Unknown"),
            size=data.get("size", 0),
            icon=data.get("icon", ""),
            expansions=data.get("expansions", []),
            splits=data.get("splits", []),
            game_input=data.get("input", {}),
            settings=data.get("settings", {}),
        )


def load_library() -> list[Game]:
    if not GAMES_DIR.is_dir():
        return []
    games = []
    for child in sorted(GAMES_DIR.iterdir()):
        if child.is_dir():
            game = Game.load(child)
            if game:
                games.append(game)
    return games


def inspect_xapk(path: Path) -> Game:
    """Read an XAPK: manifest, icon, ABIs, engine. Does not extract payloads."""
    path = Path(path)
    with zipfile.ZipFile(path) as xapk:
        names = xapk.namelist()
        meta = {}
        if "manifest.json" in names:
            meta = json.loads(xapk.read("manifest.json").decode("utf-8-sig", "replace"))

        base_apk = None
        for entry in names:
            if entry.lower().endswith(".apk"):
                base_apk = entry
                break
        if base_apk is None:
            raise ValueError("No APK inside this XAPK.")

        abis: list[str] = []
        engine = "Unknown"
        graphics = "Unknown"
        with tempfile.TemporaryDirectory(prefix="lac-inspect-") as tmp:
            apk_path = Path(tmp) / "base.apk"
            with xapk.open(base_apk) as src, open(apk_path, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            with zipfile.ZipFile(apk_path) as apk:
                for entry in apk.namelist():
                    parts = entry.split("/")
                    if len(parts) >= 3 and parts[0] == "lib" and parts[2].endswith(".so"):
                        abi = ABI_DIRS.get(parts[1], parts[1])
                        if abi not in abis:
                            abis.append(abi)
                    if entry == "assets/bin/Data/Managed/Metadata/global-metadata.dat":
                        engine = "Unity (IL2CPP)"
                    elif entry.startswith("assets/bin/Data/") and engine == "Unknown":
                        engine = "Unity"
                    if entry.startswith("lib/") and parts[-1].startswith("libunity.so"):
                        graphics = "Vulkan / OpenGL ES"
                    if entry.endswith("libil2cpp.so") and graphics == "Unknown":
                        graphics = "Vulkan / OpenGL ES"

        package = meta.get("package_name") or "unknown"
        game_dir = GAMES_DIR / package
        game_dir.mkdir(parents=True, exist_ok=True)

        icon_path = ""
        if "icon.png" in names:
            icon_file = game_dir / "icon.png"
            icon_file.write_bytes(xapk.read("icon.png"))
            icon_path = str(icon_file)

        expansions = [entry for entry in (meta.get("expansions") or [])
                      if isinstance(entry, dict)]
        splits = [entry.get("file", "") for entry in (meta.get("split_apks") or [])
                  if isinstance(entry, dict) and entry.get("file")]
        game = Game(
            package=package,
            name=meta.get("name") or package,
            version=meta.get("version_name", ""),
            version_code=str(meta.get("version_code", "")),
            source=str(path.resolve()),
            abis=abis,
            engine=engine,
            graphics=graphics,
            size=int(meta.get("total_size", 0) or 0),
            icon=icon_path,
            expansions=expansions,
            splits=splits,
        )
        game.save()
        return game


def payload_members(game: Game) -> dict[str, list[str]]:
    """What an XAPK holds: every APK (base and splits) and every OBB."""
    src = Path(game.source)
    if not src.is_file():
        return {"apks": [], "obbs": []}
    with zipfile.ZipFile(src) as xapk:
        names = xapk.namelist()
    apks = [n for n in names if n.lower().endswith(".apk")]
    obbs = [n for n in names if n.lower().endswith(".obb")]
    return {"apks": apks, "obbs": obbs}


def extract_payload(game: Game, progress=None) -> dict[str, list[Path]]:
    """Extract every APK and OBB beside the game entry.

    Splits and expansion files keep the name from the XAPK. A file that is
    already there with the same size is skipped, so a second press is cheap.
    """
    src = Path(game.source)
    if not src.is_file():
        raise FileNotFoundError(f"Source XAPK is gone: {src}")
    out = game.dir / "files"
    out.mkdir(parents=True, exist_ok=True)
    written: dict[str, list[Path]] = {"apks": [], "obbs": []}
    with zipfile.ZipFile(src) as xapk:
        members = [n for n in xapk.namelist()
                   if n.lower().endswith(".apk") or n.lower().endswith(".obb")]
        for i, name in enumerate(members, 1):
            if progress:
                progress(i, len(members), name)
            target = out / Path(name).name
            if not (target.is_file() and target.stat().st_size == xapk.getinfo(name).file_size):
                with xapk.open(name) as fsrc, open(target, "wb") as fdst:
                    shutil.copyfileobj(fsrc, fdst, 4 * 1024 * 1024)
            (written["obbs"] if name.lower().endswith(".obb") else written["apks"]).append(target)
    return written


def base_apk(game: Game) -> Path | None:
    """The APK that carries the native libraries and assets."""
    files = game.dir / "files"
    if not files.is_dir():
        return None
    candidates = sorted(files.glob("*.apk"), key=lambda path: (len(path.stem), path.name))
    return candidates[0] if candidates else None


def extract_libs(game: Game, abi: str | None = None) -> Path | None:
    """Unpack the game's native libraries out of the base APK.

    The native loader needs plain files, not entries in a zip. The ABI picks
    the folder; arm64-v8a is preferred because it is the newer build.
    """
    apk = base_apk(game)
    if apk is None:
        return None
    # The library records the ABI as arm64 or arm; an APK names the folder
    # arm64-v8a or armeabi-v7a.
    folders = {"arm64": "arm64-v8a", "arm64-v8a": "arm64-v8a",
               "arm": "armeabi-v7a", "armeabi-v7a": "armeabi-v7a",
               "x86_64": "x86_64", "x86": "x86"}
    wanted = abi or next((a for a in game.abis if a in ("arm64", "arm64-v8a")),
                         game.abis[0] if game.abis else "arm64")
    preferred = folders.get(wanted, wanted)
    target = game.dir / "libs" / preferred
    target.mkdir(parents=True, exist_ok=True)
    prefix = f"lib/{preferred}/"
    with zipfile.ZipFile(apk) as archive:
        for info in archive.infolist():
            if not info.filename.startswith(prefix) or not info.filename.endswith(".so"):
                continue
            dest = target / Path(info.filename).name
            if dest.is_file() and dest.stat().st_size == info.file_size:
                continue
            with archive.open(info) as fsrc, open(dest, "wb") as fdst:
                shutil.copyfileobj(fsrc, fdst, 4 * 1024 * 1024)
    return target


def human_size(num: int) -> str:
    value = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1000 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000.0
    return f"{value:.1f} GB"
