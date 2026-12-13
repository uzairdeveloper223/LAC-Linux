"""List and export assets from the game's Unity bundles.

Usage:
  lac_assets.py list   <xapk|apk|obb|data.unity3d> [--type Texture2D]
  lac_assets.py search <xapk|apk|obb|data.unity3d> <pattern>
  lac_assets.py export <xapk|apk|obb|data.unity3d> <outdir> [--types Mesh,Texture2D,TextAsset] [--match gun,rifle]

UnityPy reads the bundles. A XAPK, APK or OBB is opened, the Unity data is
pulled out to a cache folder, then read.
"""

from __future__ import annotations

import argparse
import os
import sys
import zipfile
from collections import Counter
from pathlib import Path

CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "lac-linux" / "assets"


def find_unity_files(path: Path, cache_dir: Path) -> list[Path]:
    """Return the files UnityPy should load for this input."""
    if path.is_dir():
        return sorted(p for p in path.iterdir() if p.suffix in (".unity3d", ".assets", ".resource", ".bundle"))
    if path.suffix in (".unity3d", ".assets", ".bundle"):
        return [path]
    if path.suffix in (".xapk", ".apk", ".obb", ".zip"):
        cache_dir.mkdir(parents=True, exist_ok=True)
        found: list[Path] = []
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                base = Path(member).name
                if (base.endswith(("data.unity3d", ".assets", ".bundle"))
                        or base.startswith("sharedassets")
                        or base == "unity default resources"):
                    target = cache_dir / base
                    found.append(target)
                    if not target.exists() or target.stat().st_size != archive.getinfo(member).file_size:
                        print(f"extracting {member} -> {target}", file=sys.stderr)
                        with archive.open(member) as src, open(target, "wb") as dst:
                            while chunk := src.read(8 * 1024 * 1024):
                                dst.write(chunk)
        return found
    raise SystemExit(f"Unsupported input: {path}")


def load_env(files: list[Path]):
    import UnityPy

    bundles = [f for f in files if f.suffix in (".unity3d", ".assets", ".bundle")]
    if not bundles:
        raise SystemExit("No Unity bundle found.")
    env = UnityPy.load(str(bundles[0]))
    # Unity also reads files that sit next to the bundle by name, such as
    # "unity default resources" and sharedassets*.resource.
    for extra in bundles[0].parent.iterdir():
        if extra == bundles[0] or not extra.is_file():
            continue
        try:
            env.load_file(str(extra))
        except Exception:  # noqa: BLE001
            pass
    return env


def peek_name(obj) -> str:
    try:
        return obj.peek_name() or ""
    except Exception:  # noqa: BLE001
        try:
            return getattr(obj.read(), "m_Name", "") or ""
        except Exception:  # noqa: BLE001
            return ""


def list_objects(env, only: str | None) -> None:
    counts: Counter[str] = Counter()
    for obj in env.objects:
        counts[obj.type.name] += 1
    print("Objects by type:")
    for type_name, count in counts.most_common():
        print(f"  {type_name:<24} {count}")
    if only:
        print(f"\nNames ({only}):")
        shown = 0
        for obj in env.objects:
            if obj.type.name != only:
                continue
            print(f"  {peek_name(obj)}")
            shown += 1
            if shown >= 400:
                break


def search_objects(env, pattern: str) -> None:
    import re

    regex = re.compile(pattern, re.IGNORECASE)
    hits = Counter()
    for obj in env.objects:
        if obj.type.name not in ("GameObject", "Mesh", "Texture2D", "Material", "AudioClip", "Sprite"):
            continue
        name = peek_name(obj)
        if name and regex.search(name):
            hits[obj.type.name] += 1
            print(f"{obj.type.name:<12} {name}")
    print(f"\n{hits.total()} matches")


def write_mesh(mesh, destination: Path) -> None:
    """UnityPy returns the OBJ as text, or as a dict for multi-part meshes."""
    result = mesh.export("obj")
    if isinstance(result, dict):
        for filename, text in result.items():
            Path(destination).with_name(filename).write_text(text)
    else:
        Path(destination).write_text(result)


def export_objects(env, outdir: Path, types: set[str], match: str = "") -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    written = Counter()
    terms = [t.strip().lower() for t in match.split(",") if t.strip()]
    for obj in env.objects:
        type_name = obj.type.name
        if types and type_name not in types:
            continue
        if terms:
            low = peek_name(obj).lower()
            if not any(term in low for term in terms):
                continue
        try:
            data = obj.read()
        except Exception as exc:  # noqa: BLE001
            print(f"skip {obj.path_id}: {exc}", file=sys.stderr)
            continue
        name = (getattr(data, "m_Name", "") or f"{type_name}_{obj.path_id}").replace("/", "_")
        target_dir = outdir / type_name
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            if type_name in ("Texture2D", "Sprite"):
                image = data.image
                if image is None:
                    continue
                destination = target_dir / f"{name}.png"
                image.save(destination)
                written[type_name] += 1
            elif type_name == "Mesh":
                destination = target_dir / f"{name}.obj"
                try:
                    write_mesh(data, destination)
                    written[type_name] += 1
                except Exception as exc:  # noqa: BLE001
                    print(f"mesh {name}: {exc}", file=sys.stderr)
            elif type_name in ("TextAsset", "MonoBehaviour", "AudioClip"):
                raw = getattr(data, "script", None) or getattr(data, "m_Script", None)
                if isinstance(raw, bytes):
                    (target_dir / f"{name}.bytes").write_bytes(raw)
                    written[type_name] += 1
        except Exception as exc:  # noqa: BLE001
            print(f"skip {name}: {exc}", file=sys.stderr)
    print("Exported:")
    for type_name, count in written.items():
        print(f"  {type_name:<16} {count}")


def _read_pointer(pointer):
    """Components are stored as ComponentPair; children as plain PPtr.

    A pointer into a file that is not here (Unity's default resources, an
    asset server bundle) returns None instead of stopping the export.
    """
    if pointer is None:
        return None
    inner = pointer if callable(getattr(pointer, "read", None)) else getattr(pointer, "component", None)
    if inner is None:
        return None
    try:
        return inner.read()
    except Exception:  # noqa: BLE001
        return None


def _children(component):
    for child in getattr(component, "m_Children", None) or []:
        transform = _read_pointer(child)
        if transform is None:
            continue
        game_object = _read_pointer(transform.m_GameObject)
        if game_object is not None:
            yield game_object


def _walk(game_object):
    yield game_object
    stack = [game_object]
    while stack:
        current = stack.pop()
        for component_ptr in current.m_Component:
            component = _read_pointer(component_ptr)
            if component is None:
                continue
            for child in _children(component):
                stack.append(child)
                yield child


def export_prefabs(env, outdir: Path, pattern: str) -> None:
    """Find GameObjects by name, walk their hierarchy, write meshes and textures."""
    import json
    import re

    regex = re.compile(pattern, re.IGNORECASE)
    targets = []
    for obj in env.objects:
        if obj.type.name == "GameObject" and regex.search(peek_name(obj)):
            targets.append(obj)
    if not targets:
        print(f"No GameObject matches {pattern!r}.", file=sys.stderr)
        return

    outdir.mkdir(parents=True, exist_ok=True)
    manifests: dict[str, dict] = {}
    for obj in targets:
        try:
            root = obj.read()
        except Exception:  # noqa: BLE001
            continue
        if root is None:
            continue
        name = (root.m_Name or f"prefab_{obj.path_id}").replace("/", "_")
        folder = outdir / name
        mesh_dir = folder / "meshes"
        texture_dir = folder / "textures"
        manifest = manifests.setdefault(name, {
            "prefab": name, "meshes": [], "textures": [], "materials": [],
        })
        for game_object in _walk(root):
            for component_ptr in game_object.m_Component:
                component = _read_pointer(component_ptr)
                if component is None:
                    continue
                kind = component.__class__.__name__
                mesh_ptr = getattr(component, "m_Mesh", None)
                if kind in ("MeshFilter", "SkinnedMeshRenderer") and mesh_ptr is not None:
                    try:
                        mesh = mesh_ptr.read()
                    except Exception:  # noqa: BLE001
                        mesh = None
                    if mesh is None or not getattr(mesh, "m_Name", ""):
                        continue
                    mesh_dir.mkdir(parents=True, exist_ok=True)
                    target = mesh_dir / f"{mesh.m_Name}.obj"
                    if not target.exists():
                        try:
                            write_mesh(mesh, target)
                        except Exception as exc:  # noqa: BLE001
                            print(f"mesh {mesh.m_Name}: {exc}", file=sys.stderr)
                    if mesh.m_Name not in manifest["meshes"]:
                        manifest["meshes"].append(mesh.m_Name)
                for material_ptr in getattr(component, "m_Materials", None) or []:
                    try:
                        material = material_ptr.read()
                    except Exception:  # noqa: BLE001
                        continue
                    if material is None:
                        continue
                    manifest["materials"].append(material.m_Name)
                    properties = getattr(material, "m_SavedProperties", None)
                    for texture_env in getattr(properties, "m_TexEnvs", None) or []:
                        texture_ptr = texture_env[1].m_Texture
                        try:
                            texture = texture_ptr.read() if texture_ptr else None
                        except Exception:  # noqa: BLE001
                            continue
                        if texture is None or not getattr(texture, "m_Name", ""):
                            continue
                        try:
                            image = texture.image
                        except Exception:  # noqa: BLE001
                            continue
                        if image is None:
                            continue
                        texture_dir.mkdir(parents=True, exist_ok=True)
                        image.save(texture_dir / f"{texture.m_Name}.png")
                        manifest["textures"].append(texture.m_Name)
    for name, manifest in manifests.items():
        folder = outdir / name
        folder.mkdir(parents=True, exist_ok=True)
        manifest["textures"] = sorted(set(manifest["textures"]))
        manifest["materials"] = sorted(set(manifest["materials"]))
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
        print(f"{name}: {len(manifest['meshes'])} meshes, "
              f"{len(manifest['textures'])} textures, "
              f"{len(manifest['materials'])} materials")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list")
    p_list.add_argument("input", type=Path)
    p_list.add_argument("--type")

    p_export = sub.add_parser("export")
    p_export.add_argument("input", type=Path)
    p_export.add_argument("outdir", type=Path)
    p_export.add_argument("--types", default="Texture2D,Mesh,TextAsset")
    p_export.add_argument("--match", default="",
                          help="only names containing one of these words, comma separated")

    p_search = sub.add_parser("search")
    p_search.add_argument("input", type=Path)
    p_search.add_argument("pattern")

    p_prefab = sub.add_parser("prefab", help="export a GameObject with its meshes and textures")
    p_prefab.add_argument("input", type=Path)
    p_prefab.add_argument("outdir", type=Path)
    p_prefab.add_argument("pattern")

    args = parser.parse_args(argv)
    cache_dir = CACHE / args.input.stem
    files = find_unity_files(args.input, cache_dir)
    env = load_env(files)
    if args.cmd == "list":
        list_objects(env, args.type)
    elif args.cmd == "search":
        search_objects(env, args.pattern)
    elif args.cmd == "prefab":
        export_prefabs(env, args.outdir, args.pattern)
    else:
        export_objects(env, args.outdir,
                       {t.strip() for t in args.types.split(",") if t.strip()},
                       args.match)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
