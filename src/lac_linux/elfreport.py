"""Read a game's native libraries and report what the loader must provide.

This is the loader's work list: which Android libraries the game needs, and for
each one how many symbols it imports. A symbol is either "host" (glibc can
answer it), "android" (we must write a shim) or "jni" (the game asks Java).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

HOST_LIBS = {"libc.so", "libm.so", "libdl.so", "libz.so", "libstdc++.so", "libc++_shared.so"}
ANDROID_LIBS = {
    "liblog.so": "logging",
    "libandroid.so": "native window, asset manager, storage manager",
    "libEGL.so": "EGL surface and context",
    "libGLESv2.so": "OpenGL ES 2/3",
    "libGLESv1_CM.so": "OpenGL ES 1",
    "libmediandk.so": "media codec and extractor",
    "libOpenSLES.so": "audio",
    "libjnigraphics.so": "bitmap access",
    "libvulkan.so": "Vulkan",
    "libaaudio.so": "low latency audio",
}

JNI_PREFIXES = ("JNI_OnLoad", "JNI_OnUnload", "Java_", "JNI_")


@dataclass
class LibraryReport:
    name: str
    size: int = 0
    needed: list[str] = field(default_factory=list)
    imports: dict[str, list[str]] = field(default_factory=dict)
    defined: int = 0
    error: str = ""

    @property
    def import_count(self) -> int:
        return sum(len(v) for v in self.imports.values())


def _classify(symbol: str) -> str:
    if symbol.startswith(JNI_PREFIXES):
        return "jni"
    return "symbol"


def read_library(path: Path, limit: int = 40) -> LibraryReport:
    from elftools.elf.elffile import ELFFile

    report = LibraryReport(name=path.name, size=path.stat().st_size)
    try:
        with open(path, "rb") as handle:
            elf = ELFFile(handle)
            dynamic = elf.get_section_by_name(".dynamic")
            if dynamic is not None:
                for tag in dynamic.iter_tags():
                    if tag.entry.d_tag == "DT_NEEDED":
                        report.needed.append(tag.needed)
            dynsym = elf.get_section_by_name(".dynsym")
            if dynsym is not None:
                for symbol in dynsym.iter_symbols():
                    if symbol["st_shndx"] != "SHN_UNDEF":
                        if symbol.name:
                            report.defined += 1
                        continue
                    name = symbol.name
                    if not name:
                        continue
                    kind = _classify(name)
                    report.imports.setdefault(kind, [])
                    if len(report.imports[kind]) < limit:
                        report.imports[kind].append(name)
    except Exception as exc:  # noqa: BLE001
        report.error = str(exc)
    return report


def shim_plan(libraries: list[Path]) -> dict:
    reports = [read_library(p) for p in libraries]
    needed: dict[str, set[str]] = {}
    for report in reports:
        for lib in report.needed:
            needed.setdefault(lib, set()).add(report.name)
    android = {lib: sorted(users) for lib, users in needed.items() if lib in ANDROID_LIBS}
    host = {lib: sorted(users) for lib, users in needed.items() if lib in HOST_LIBS}
    unknown = sorted(lib for lib in needed if lib not in ANDROID_LIBS and lib not in HOST_LIBS)
    return {
        "libraries": reports,
        "android": android,
        "host": host,
        "unknown": unknown,
    }


def print_report(libraries: list[Path]) -> None:
    plan = shim_plan(libraries)
    for report in plan["libraries"]:
        print(f"{report.name}  {report.size / 1_000_000:.1f} MB"
              f"  {report.defined} exports  {report.import_count} imports")
        if report.error:
            print(f"  error: {report.error}")
            continue
        for kind, names in report.imports.items():
            print(f"  {kind}: {', '.join(names[:12])}{' …' if len(names) > 12 else ''}")
    print("\nAndroid libraries to shim:")
    for lib, users in plan["android"].items():
        print(f"  {lib:<16} {ANDROID_LIBS[lib]:<40} used by {', '.join(users)}")
    print("\nHost libraries:")
    for lib, users in plan["host"].items():
        print(f"  {lib:<16} used by {', '.join(users)}")
    if plan["unknown"]:
        print("\nUnknown libraries: " + ", ".join(plan["unknown"]))


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: lac-elfreport <file.so> [...]", file=sys.stderr)
        return 2
    print_report([Path(p) for p in argv])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
