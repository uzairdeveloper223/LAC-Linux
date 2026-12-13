"""Install bifrost-emu from inside the app.

bifrost-emu runs ARM64 Android apps on x86-64 Linux. Its installer is an
AppImage that copies the emulator and an Android runtime into ~/.local. This
module downloads it, checks the pinned size and SHA-256, then runs it without
questions.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from .library import DATA_DIR

VERSION = "2.0.0-rc.3"
URL = ("https://github.com/sloppyman2567/bifrost-emu/releases/download/"
       f"v{VERSION}/Bifrost-Installer-{VERSION}-x86_64.AppImage")
NAME = f"Bifrost-Installer-{VERSION}-x86_64.AppImage"
SIZE = 199129592
SHA256 = "56630e537415bffb9a75ff1ad2719a731007e89dddfa42ed9d9a33fa969b3707"


def tools_dir() -> Path:
    return DATA_DIR / "tools"


def installer_path() -> Path:
    return tools_dir() / NAME


def emulator_path() -> Path:
    return Path.home() / ".local" / "bin" / "bifrost-emu"


def is_installed() -> bool:
    return emulator_path().is_file() or shutil.which("bifrost-emu") is not None


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def download(progress=None) -> Path:
    """Fetch the AppImage. Returns a verified file. progress(done, total)."""
    target = installer_path()
    if target.is_file() and target.stat().st_size == SIZE and _digest(target) == SHA256:
        return target
    tools_dir().mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    done = 0
    request = urllib.request.Request(URL, headers={"User-Agent": "lac-linux"})
    with urllib.request.urlopen(request, timeout=60) as response, open(partial, "wb") as handle:
        total = int(response.headers.get("Content-Length") or SIZE)
        while chunk := response.read(1 * 1024 * 1024):
            handle.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if partial.stat().st_size != SIZE or _digest(partial) != SHA256:
        partial.unlink(missing_ok=True)
        raise RuntimeError("The installer download did not match its pinned hash.")
    os.replace(partial, target)
    target.chmod(0o755)
    return target


def install(progress=None) -> None:
    """Run the installer in terminal mode. progress(line)."""
    appimage = download()
    if not os.access(appimage, os.X_OK):
        appimage.chmod(0o755)
    env = dict(os.environ)
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    prefix = str(Path.home() / ".local")
    with tempfile.TemporaryFile("w+", encoding="utf-8") as log:
        process = subprocess.Popen(
            [str(appimage), "--cli", "--yes", "--prefix", prefix],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )
        assert process.stdout is not None
        for line in process.stdout:
            cleaned = line.rstrip("\n")
            if progress and cleaned.strip():
                progress(cleaned)
        code = process.wait()
    if code != 0:
        raise RuntimeError(f"The installer exited with code {code}.")
