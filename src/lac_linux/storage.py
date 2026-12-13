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


def obb_files(game: Game) -> list[Path]:
    """Every OBB of the game, extracted to the library when missing."""
    files_dir = game.dir / "files"
    found = sorted(files_dir.glob("*.obb")) if files_dir.is_dir() else []
    source = Path(game.source) if game.source else None
    if not (source and source.is_file()):
        return found
    import shutil
    import zipfile

    files_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".obb")]
        for member in members:
            target = files_dir / Path(member).name
            expected = archive.getinfo(member).file_size
            if target.is_file() and target.stat().st_size == expected:
                if target not in found:
                    found.append(target)
                continue
            with archive.open(member) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, 8 * 1024 * 1024)
            found.append(target)
    return found


def bifrost_obb_dir(package: str) -> Path:
    """Where bifrost-emu (Asgard) keeps an installed app's OBBs."""
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return (base / "bifrost" / "android" / package / "managed" / "rootfs"
            / "storage" / "emulated" / "0" / "Android" / "obb" / package)


def obb_targets(game: Game) -> list[tuple[str, Path]]:
    """Every runtime on this machine that reads this game's OBBs.

    A target counts only when its parent directory exists, so nothing is
    created for a runtime the user does not have.
    """
    targets: list[tuple[str, Path]] = [("LAC Linux", paths(game)["external_obb"])]
    bases = [Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")),
             Path.home() / ".local" / "share"]
    seen = {p for _label, p in targets}
    for base in bases:
        for variant, label in (("managed/rootfs", "bifrost-emu"),
                               ("rootfs", "bifrost-emu")):
            candidate = (base / "bifrost" / "android" / game.package / variant
                         / "storage" / "emulated" / "0" / "Android" / "obb" / game.package)
            if candidate.parent.is_dir() and candidate not in seen:
                targets.append((label, candidate))
                seen.add(candidate)
        waydroid = (base / "waydroid" / "data" / "media" / "0" / "Android"
                    / "obb" / game.package)
        if waydroid.parent.is_dir() and waydroid not in seen:
            targets.append(("Waydroid", waydroid))
            seen.add(waydroid)
    return targets


def place_obbs(game: Game, progress=None) -> list[dict]:
    """Put every OBB where every installed runtime looks for it.

    A hard link is used when the file systems agree so a 400 MB OBB is not
    copied twice; otherwise the file is copied.
    """
    obbs = obb_files(game)
    if not obbs:
        return []
    results: list[dict] = []
    for index, (_label, target_dir) in enumerate(obb_targets(game), 1):
        target_dir.mkdir(parents=True, exist_ok=True)
        for obb in obbs:
            target = target_dir / obb.name
            if progress:
                progress(index, len(obb_targets(game)), target_dir.name)
            if target.is_file() and target.stat().st_size == obb.stat().st_size:
                results.append({"target": target, "action": "present"})
                continue
            if target.is_symlink() or target.exists():
                target.unlink()
            action = "linked"
            try:
                os.link(obb, target)
            except OSError:
                import shutil

                shutil.copyfile(obb, target)
                action = "copied"
            results.append({"target": target, "action": action})
    return results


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
