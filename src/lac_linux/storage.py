"""Android-shaped storage for a game.

The game asks Android for paths like /data/user/0/<pkg>/files and
/storage/emulated/0/Android/data/<pkg>. We give each game a private tree that
looks the same, so saves, settings and the OBB land in a folder you own.
"""

from __future__ import annotations

import os
from pathlib import Path

from .library import Game

# Linux folder -> Android path it stands for.
LAYOUT = {
    "internal": "/data/data/{pkg}",
    "user": "/data/user/0/{pkg}",
    "external": "/storage/emulated/0",
    "external_data": "/storage/emulated/0/Android/data/{pkg}",
    "external_obb": "/storage/emulated/0/Android/obb/{pkg}",
    "external_media": "/storage/emulated/0/Android/media/{pkg}",
}

INTERNAL_SUBDIRS = ("files", "cache", "databases", "shared_prefs", "no_backup", "code_cache")
EXTERNAL_SUBDIRS = ("files", "cache", "no_backup")


def root(game: Game) -> Path:
    return game.dir / "android"


def paths(game: Game) -> dict[str, Path]:
    base = root(game)
    pkg = game.package
    return {
        "root": base,
        "internal": base / "data" / "data" / pkg,
        "user": base / "data" / "user" / "0" / pkg,
        "external": base / "storage" / "emulated" / "0",
        "external_data": base / "storage" / "emulated" / "0" / "Android" / "data" / pkg,
        "external_obb": base / "storage" / "emulated" / "0" / "Android" / "obb" / pkg,
        "external_media": base / "storage" / "emulated" / "0" / "Android" / "media" / pkg,
    }


def ensure(game: Game) -> dict[str, Path]:
    """Create the tree once. Safe to call every launch."""
    tree = paths(game)
    for key in ("internal", "external_obb", "external_media"):
        tree[key].mkdir(parents=True, exist_ok=True)
    for name in INTERNAL_SUBDIRS:
        (tree["internal"] / name).mkdir(exist_ok=True)
    for name in EXTERNAL_SUBDIRS:
        (tree["external_data"] / name).mkdir(parents=True, exist_ok=True)

    # /data/user/0/<pkg> is the same directory as /data/data/<pkg>.
    if not os.path.lexists(tree["user"]):
        tree["user"].parent.mkdir(parents=True, exist_ok=True)
        try:
            tree["user"].symlink_to(Path("../../data") / game.package)
        except OSError:
            tree["user"].mkdir(exist_ok=True)

    # /sdcard is another name for /storage/emulated/0.
    sdcard = tree["root"] / "sdcard"
    if not os.path.lexists(sdcard):
        try:
            sdcard.symlink_to(Path("storage/emulated/0"))
        except OSError:
            sdcard.mkdir(exist_ok=True)
    return tree


def place_obb(game: Game) -> Path | None:
    """Put the OBB where the game looks for it."""
    files_dir = game.dir / "files"
    obbs = sorted(files_dir.glob("*.obb")) if files_dir.is_dir() else []
    if not obbs:
        return None
    target_dir = paths(game)["external_obb"]
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / obbs[0].name
    if target.is_symlink() or target.exists():
        if target.is_symlink() and target.resolve() == obbs[0].resolve():
            return target
        target.unlink()
    try:
        target.symlink_to(obbs[0].resolve())
    except OSError:
        import shutil

        shutil.copyfile(obbs[0], target)
    return target


def obb_from_xapk(game: Game) -> Path | None:
    """The game's OBB, extracted to the library if it is not there yet."""
    files_dir = game.dir / "files"
    if files_dir.is_dir():
        for candidate in sorted(files_dir.glob("*.obb")):
            return candidate
    source = Path(game.source) if game.source else None
    if not (source and source.is_file()):
        return None
    import shutil
    import zipfile

    files_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".obb")]
        if not members:
            return None
        member = members[0]
        target = files_dir / Path(member).name
        if not target.is_file() or target.stat().st_size != archive.getinfo(member).file_size:
            with archive.open(member) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, 8 * 1024 * 1024)
    return target


# Where bifrost-emu (Asgard) keeps an installed app's external storage.
def bifrost_obb_dir(package: str) -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return (base / "bifrost" / "android" / package / "managed" / "rootfs"
            / "storage" / "emulated" / "0" / "Android" / "obb" / package)


def install_obb_for_bifrost(game: Game) -> Path | None:
    """Copy the OBB into the place bifrost-emu's Android layer reads."""
    obb = obb_from_xapk(game)
    if obb is None:
        return None
    target_dir = bifrost_obb_dir(game.package)
    if not target_dir.parent.is_dir():
        return None
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / obb.name
    if target.is_file() and target.stat().st_size == obb.stat().st_size:
        return target
    import shutil

    shutil.copyfile(obb, target)
    return target


def map_path(game: Game, android_path: str) -> Path:
    """Turn an Android path into a host path inside the game's prefix."""
    tree = paths(game)
    pkg = game.package
    known = {
        f"/data/data/{pkg}": tree["internal"],
        f"/data/user/0/{pkg}": tree["internal"],
        f"/storage/emulated/0/Android/data/{pkg}": tree["external_data"],
        f"/storage/emulated/0/Android/obb/{pkg}": tree["external_obb"],
        f"/storage/emulated/0/Android/media/{pkg}": tree["external_media"],
        f"/sdcard/Android/data/{pkg}": tree["external_data"],
        "/sdcard": tree["external"],
        "/storage/emulated/0": tree["external"],
    }
    for prefix in sorted(known, key=len, reverse=True):
        if android_path == prefix or android_path.startswith(prefix + "/"):
            rest = android_path[len(prefix):].lstrip("/")
            return known[prefix] / rest if rest else known[prefix]
    raise KeyError(f"No mapping for {android_path}")


def env_for(game: Game) -> dict[str, str]:
    """Environment the loader passes to the game process."""
    tree = ensure(game)
    return {
        "ANDROID_DATA": str(tree["root"] / "data"),
        "ANDROID_ROOT": str(tree["root"] / "system"),
        "EXTERNAL_STORAGE": str(tree["external"]),
        "HOME": str(tree["internal"]),
        "TMPDIR": str(tree["internal"] / "cache"),
        "XDG_DATA_HOME": str(tree["internal"] / "files"),
    }


def ensure_env_dirs(game: Game) -> None:
    tree = ensure(game)
    for key in ("root",):
        (tree[key] / "system").mkdir(parents=True, exist_ok=True)
    os.makedirs(tree["internal"] / "cache", exist_ok=True)
