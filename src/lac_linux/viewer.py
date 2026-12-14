"""Texture and model viewer for the assets of one game.

The export tool writes PNG textures and OBJ meshes into the game folder.
This page reads those files, shows the pictures, and draws a quick wireframe
for each mesh so a model can be checked without another program.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import storage  # noqa: E402
from .library import Game  # noqa: E402

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
MODEL_SUFFIX = ".obj"


@dataclass
class Texture:
    path: Path
    width: int = 0
    height: int = 0

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def size(self) -> str:
        return f"{self.width} × {self.height}" if self.width else "unknown size"


@dataclass
class Model:
    path: Path
    vertices: list[tuple[float, float, float]] = field(default_factory=list)
    faces: int = 0
    edges: list[tuple[int, int]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def size(self) -> str:
        if not self.vertices:
            return "empty"
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        zs = [v[2] for v in self.vertices]
        return (f"{len(self.vertices)} verts · {self.faces} faces · "
                f"{max(xs) - min(xs):.2f} × {max(ys) - min(ys):.2f} × {max(zs) - min(zs):.2f}")


def read_obj(path: Path) -> Model:
    """Read the vertices, and the first edges, of a Wavefront OBJ."""
    model = Model(path=path)
    verts = model.vertices
    try:
        with open(path, "r", errors="replace") as handle:
            for line in handle:
                if line.startswith("v "):
                    parts = line.split()
                    if len(parts) >= 4:
                        try:
                            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
                        except ValueError:
                            continue
                elif line.startswith("f "):
                    index = []
                    for token in line.split()[1:]:
                        try:
                            index.append(int(token.split("/")[0]) - 1)
                        except ValueError:
                            continue
                    if len(index) >= 2:
                        model.faces += 1
                        if model.faces <= 3000:
                            for a, b in zip(index, index[1:] + index[:1]):
                                if 0 <= a < len(verts) and 0 <= b < len(verts):
                                    model.edges.append((a, b))
    except OSError:
        pass
    return model


def texture_info(path: Path) -> Texture:
    tex = Texture(path=path)
    try:
        texture = Gdk.Texture.new_from_filename(str(path))
        tex.width = texture.get_width()
        tex.height = texture.get_height()
    except GLib.Error:
        pass
    return tex


def scan(folder: Path) -> tuple[list[Texture], list[Model]]:
    textures: list[Texture] = []
    models: list[Model] = []
    if folder.is_dir():
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix in IMAGE_SUFFIXES:
                textures.append(texture_info(path))
            elif suffix == MODEL_SUFFIX:
                models.append(read_obj(path))
    return textures, models


def project(model: Model, width: int, height: int) -> list[tuple[float, float, float, float]]:
    """Rotate the model and fit it to the drawing area. Returns line ends."""
    if not model.vertices or not model.edges:
        return []
    yaw = math.radians(35.0)
    pitch = math.radians(20.0)
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    cos_pitch, sin_pitch = math.cos(pitch), math.sin(pitch)
    points: list[tuple[float, float]] = []
    for x, y, z in model.vertices:
        xr = x * cos_yaw - z * sin_yaw
        zr = x * sin_yaw + z * cos_yaw
        yr = y * cos_pitch - zr * sin_pitch
        points.append((xr, yr))
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    span_x = max(xs) - min(xs) or 1.0
    span_y = max(ys) - min(ys) or 1.0
    scale = min((width - 40) / span_x, (height - 40) / span_y)
    cx = (max(xs) + min(xs)) / 2
    cy = (max(ys) + min(ys)) / 2
    lines = []
    for a, b in model.edges:
        ax = (points[a][0] - cx) * scale + width / 2
        ay = height / 2 - (points[a][1] - cy) * scale
        bx = (points[b][0] - cx) * scale + width / 2
        by = height / 2 - (points[b][1] - cy) * scale
        lines.append((ax, ay, bx, by))
    return lines


class ModelPreview(Gtk.DrawingArea):
    def __init__(self, on_hint):
        super().__init__()
        self.model: Model | None = None
        self.on_hint = on_hint
        self.set_content_height(320)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def show_model(self, model: Model) -> None:
        self.model = model
        self.on_hint(model)
        self.queue_draw()

    def _draw(self, _area, context, width, height):
        context.set_source_rgb(0.05, 0.05, 0.06)
        context.paint()
        if self.model is None:
            return
        lines = project(self.model, width, height)
        if not lines:
            return
        context.set_line_width(0.7)
        context.set_source_rgba(0.55, 0.85, 1.0, 0.85)
        for ax, ay, bx, by in lines:
            context.move_to(ax, ay)
            context.line_to(bx, by)
        context.stroke()


class AssetsPage(Adw.NavigationPage):
    def __init__(self, game: Game):
        super().__init__(title="Assets")
        self.game = game
        self.folder = game.dir / "assets"
        self.models: list[Model] = []

        header = Gtk.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Assets", subtitle=game.name))
        export = Gtk.Button(label="Extract", css_classes=["suggested-action"],
                            tooltip_text="Read textures and meshes from the OBB")
        export.connect("clicked", self._on_export)
        header.pack_start(export)
        folder_button = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Open another folder")
        folder_button.connect("clicked", self._on_choose)
        header.pack_end(folder_button)

        self.stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        self.status = Adw.StatusPage(title="No assets", icon_name="image-x-generic-symbolic",
                                     description="Press Extract to read textures and meshes "
                                                 "from the OBB. This needs UnityPy.")
        self.textures_page = Gtk.ScrolledWindow(vexpand=True)
        self.models_page = self._build_models()
        self.stack.add_titled_with_icon(self.textures_page, "textures", "Textures",
                                        "image-x-generic-symbolic")
        self.stack.add_titled_with_icon(self.models_page, "models", "Models",
                                        "applications-engineering-symbolic")

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(header)
        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(self.stack)
        outer.append(self.toasts)
        self.set_child(outer)
        self.reload()

    # -- pages ------------------------------------------------------------

    def _build_models(self) -> Gtk.Widget:
        self.preview = ModelPreview(self._hint)
        self.model_hint = Gtk.Label(label="Select a model", xalign=0, css_classes=["muted"],
                                    margin_top=6, margin_bottom=6, margin_start=12)
        self.model_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE,
                                      css_classes=["boxed-list"])
        for edge in ("top", "bottom", "start", "end"):
            getattr(self.model_list, f"set_margin_{edge}")(12)
        self.model_list.connect("row-selected", self._on_model_selected)
        scroller = Gtk.ScrolledWindow(vexpand=True, child=self.model_list)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(self.preview)
        box.append(self.model_hint)
        box.append(Gtk.Separator())
        box.append(scroller)
        return box

    def _hint(self, model: Model) -> None:
        self.model_hint.set_label(f"{model.name} · {model.size}")

    # -- data -------------------------------------------------------------

    def reload(self) -> None:
        textures, models = scan(self.folder)
        self.models = models
        if not textures and not models:
            self.stack.set_visible_child(self.status)
            return
        self._fill_textures(textures)
        self._fill_models(models)
        self.stack.set_visible_child(self.textures_page if textures else self.models_page)

    def _fill_textures(self, textures: list[Texture]) -> None:
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8,
                           min_children_per_line=2, homogeneous=True, column_spacing=10,
                           row_spacing=10, margin_top=12, margin_bottom=12,
                           margin_start=12, margin_end=12)
        for tex in textures:
            button = Gtk.Button(css_classes=["flat"])
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            picture = Gtk.Picture.new_for_filename(str(tex.path))
            picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            picture.set_size_request(120, 96)
            picture.set_can_shrink(True)
            label = Gtk.Label(label=tex.name, ellipsize=3, max_width_chars=18,
                              css_classes=["caption"])
            box.append(picture)
            box.append(label)
            button.set_child(box)
            button.set_tooltip_text(f"{tex.name}\n{tex.size}")
            button.connect("clicked", self._on_texture, tex)
            flow.append(button)
        clamp = Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=1100, child=flow))
        if self.textures_page.get_child() is not None:
            self.textures_page.set_child(None)
        self.textures_page.set_child(clamp)

    def _fill_models(self, models: list[Model]) -> None:
        child = self.model_list.get_first_child()
        while child is not None:
            self.model_list.remove(child)
            child = self.model_list.get_first_child()
        for model in models:
            row = Adw.ActionRow(title=model.name, subtitle=model.size)
            row.model = model  # type: ignore[attr-defined]
            self.model_list.append(row)
        first = self.model_list.get_row_at_index(0)
        if first is not None:
            self.model_list.select_row(first)

    # -- events -----------------------------------------------------------

    def _on_model_selected(self, _list, row) -> None:
        if row is None:
            return
        self.preview.show_model(row.model)

    def _on_texture(self, _button, tex: Texture) -> None:
        dialog = Gtk.Window(transient_for=self.get_root(), modal=True, title=tex.name)
        dialog.set_default_size(640, 480)
        picture = Gtk.Picture.new_for_filename(str(tex.path))
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        header = Gtk.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=tex.name, subtitle=tex.size))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(header)
        box.append(picture)
        dialog.set_child(box)
        dialog.present()

    def _on_choose(self, _button) -> None:
        dialog = Gtk.FileDialog(title="Choose an asset folder")
        dialog.select_folder(self.get_root(), None, self._chosen)

    def _chosen(self, dialog, result) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        if folder is not None:
            self.folder = Path(folder.get_path())
            self.reload()

    def _on_export(self, button) -> None:
        obbs = storage.obb_files(self.game)
        if not obbs:
            self.toasts.add_toast(Adw.Toast(title="No OBB yet. Use Extract on the game page first."))
            return
        root = Path(__file__).resolve().parents[2]
        tool = root / "tools" / "lac_assets.py"
        if not tool.is_file():
            self.toasts.add_toast(Adw.Toast(title="The export tool is missing from this install."))
            return
        python = root / ".venv" / "bin" / "python"
        interpreter = str(python) if python.is_file() else sys.executable
        self.folder.mkdir(parents=True, exist_ok=True)
        button.set_sensitive(False)
        self.toasts.add_toast(Adw.Toast(title="Reading textures and meshes…", timeout=4))
        page = self

        def work() -> None:
            command = [interpreter, str(tool), "export", str(obbs[0]), str(page.folder),
                       "--types", "Texture2D,Mesh"]
            env = dict(os.environ)
            env["PYTHONPATH"] = str(root)
            try:
                result = subprocess.run(command, capture_output=True, text=True, env=env,
                                        cwd=str(root), timeout=1800)
                ok = result.returncode == 0
                tail = (result.stderr or result.stdout).strip().splitlines()
                detail = tail[-1] if tail else ""
            except Exception as exc:  # noqa: BLE001
                ok = False
                detail = str(exc)
            GLib.idle_add(page._export_done, ok, detail, button)

        threading.Thread(target=work, daemon=True).start()

    def _export_done(self, ok: bool, detail: str, button) -> None:
        button.set_sensitive(True)
        if ok:
            self.reload()
            self.toasts.add_toast(Adw.Toast(title="Assets ready"))
        else:
            self.toasts.add_toast(Adw.Toast(
                title=f"Export failed: {detail}" if detail else "Export failed", timeout=6))
