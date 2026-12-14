"""Main window and pages."""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_NAME, VERSION  # noqa: E402
from . import inputmap, processes, runtime, setup, storage  # noqa: E402
from .library import Game, extract_payload, human_size, inspect_xapk, load_library  # noqa: E402


MODE_NAMES = {"game": "in a world scene", "menu": "in a menu",
              "editor": "in the editor", "unknown": "state unknown"}


def describe_input(status: dict, running: bool) -> str:
    """One line about the pad and the pointer, from the helper's status file."""
    if not status:
        return "The pad starts with the game"
    if not running:
        return "The game is not running"
    mode = MODE_NAMES.get(status.get("mode", "unknown"), "state unknown")
    if status.get("captured"):
        aim = " · aiming" if status.get("aiming") else ""
        return f"Pointer captured · {mode}{aim}"
    note = str(status.get("capture_note") or "")
    if note and note not in ("captured", "no game state yet"):
        return f"Pointer free · {mode} · {note}"
    return f"Pointer free · {mode}"


def make_badge(text: str) -> Gtk.Label:
    return Gtk.Label(label=text, css_classes=["badge"], valign=Gtk.Align.CENTER)


def describe_age(seconds: int) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        minutes = seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    if seconds < 86400:
        hours = seconds // 3600
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = seconds // 86400
    return f"{days} day{'s' if days != 1 else ''} ago"


def open_path(path: Path) -> None:
    Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)


class KeyDialog(Gtk.Window):
    """Modal window that grabs the next key press or mouse button."""

    def __init__(self, parent, action_label: str, on_pick):
        super().__init__(
            transient_for=parent,
            modal=True,
            resizable=False,
            default_width=340,
            title="Change binding",
        )
        self.on_pick = on_pick

        header = Gtk.HeaderBar()
        self.set_titlebar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=24,
                      margin_bottom=24, margin_start=24, margin_end=24)
        icon = Gtk.Image(icon_name="input-keyboard-symbolic", pixel_size=48)
        title = Gtk.Label(label=action_label, css_classes=["title-3"])
        hint = Gtk.Label(label="Press a key or a mouse button.\nEsc cancels.",
                         justify=Gtk.Justification.CENTER, css_classes=["muted"])
        box.append(icon)
        box.append(title)
        box.append(hint)
        self.set_child(box)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_click)
        self.add_controller(click)
        self.present()

    def _on_key(self, _c, keyval, _keycode, _state) -> bool:
        from gi.repository import Gdk

        name = Gdk.keyval_name(keyval) or ""
        if name == "Escape":
            self.close()
            return True
        if name:
            self.on_pick(name)
            self.close()
            return True
        return False

    def _on_click(self, gesture, _n_press, _x, _y) -> None:
        button = gesture.get_current_button()
        if button in (1, 2, 3, 4, 5):
            self.on_pick(f"mouse{button}")
            self.close()


class SetupDialog(Gtk.Window):
    """Downloads and installs bifrost-emu, with a progress bar and a log."""

    def __init__(self, parent, on_done=None):
        super().__init__(transient_for=parent, modal=True, default_width=560,
                         default_height=420, title="Set up bifrost-emu")
        self.on_done = on_done

        header = Gtk.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Set up bifrost-emu"))
        self.set_titlebar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        intro = Gtk.Label(
            wrap=True, xalign=0, css_classes=["muted"],
            label=("bifrost-emu runs ARM64 Android games on this PC with no Android "
                   "container. It needs about 1.5 GB of disk and a download of about "
                   "1.2 GB, mostly the Android runtime."),
        )
        self.status = Gtk.Label(xalign=0, label="Starting…")
        self.bar = Gtk.ProgressBar(show_text=False)
        self.log = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.log.add_css_class("card")
        scroller = Gtk.ScrolledWindow(vexpand=True, child=self.log)
        scroller.add_css_class("card")

        box.append(intro)
        box.append(self.status)
        box.append(self.bar)
        box.append(scroller)
        self.set_child(box)
        self.present()
        threading.Thread(target=self._work, daemon=True).start()

    def _write(self, text: str) -> None:
        buffer = self.log.get_buffer()
        buffer.set_text((buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
                         + "\n" + text)[-20000:])
        self.log.scroll_to_iter(buffer.get_end_iter(), 0.0, False, 0.0, 1.0)

    def _fail(self, message: str) -> None:
        self.bar.pulse()
        self.status.set_label("Could not install bifrost-emu")
        self._write(message)

    def _work(self) -> None:
        try:
            GLib.idle_add(self.status.set_label, "Downloading the installer…")

            def on_download(done: int, total: int) -> None:
                fraction = done / total if total else 0
                GLib.idle_add(self.bar.set_fraction, fraction)
                GLib.idle_add(self.status.set_label,
                              f"Downloading the installer: {done / 1e6:.0f} of {total / 1e6:.0f} MB")

            setup.download(on_download)
            GLib.idle_add(self.bar.pulse)
            GLib.idle_add(self.status.set_label, "Installing the emulator and Android runtime…")

            def on_line(line: str) -> None:
                GLib.idle_add(self._write, line)
                GLib.idle_add(self.bar.pulse)

            setup.install(on_line)
            GLib.idle_add(self.bar.set_fraction, 1.0)
            GLib.idle_add(self.status.set_label, "bifrost-emu is installed. Close this window.")
            GLib.idle_add(self._write, "Done.")
            if self.on_done:
                GLib.idle_add(self.on_done)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._fail, str(exc))


class GamePage(Adw.NavigationPage):
    def __init__(self, window: "MainWindow", game: Game):
        super().__init__(title=game.name)
        self.window = window
        self.game = game
        self.game.game_input = inputmap.merged(game.game_input)
        self.game.settings = inputmap.settings_merged(game.settings)
        self.bind_labels: dict[tuple[str, str], Gtk.Label] = {}
        self.launch_button: Gtk.Button | None = None
        self.status_row: Adw.ActionRow | None = None
        self.stop_button: Gtk.Button | None = None
        self.input_row: Adw.ActionRow | None = None
        self._poll_source = 0
        self._pad_process = None

        header = Gtk.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=game.name, subtitle=f"Version {game.version}"))
        menu = Gio.Menu()
        menu.append("Reset input bindings", "game.reset_input")
        menu.append("Remove from library", "game.remove")
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                     tooltip_text="Menu")
        header.pack_end(menu_button)
        self._actions = Gio.SimpleActionGroup()
        reset = Gio.SimpleAction.new("reset_input", None)
        reset.connect("activate", self._on_reset)
        remove = Gio.SimpleAction.new("remove", None)
        remove.connect("activate", self._on_remove)
        self._actions.add_action(reset)
        self._actions.add_action(remove)
        self.insert_action_group("game", self._actions)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(header)

        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(self._build_body())
        outer.append(self.toasts)
        self.set_child(outer)
        self._poll_source = GLib.timeout_add_seconds(2, self._poll_process)
        self.connect("destroy", self._stop_polling)

    # -- body -------------------------------------------------------------

    def _build_body(self) -> Gtk.Widget:
        hero = self._build_hero()
        page = self._build_prefs()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(hero)
        box.append(page)
        return box

    def _build_hero(self) -> Gtk.Widget:
        game = self.game
        if game.icon_path.is_file():
            cover = Gtk.Picture.new_for_filename(str(game.icon_path))
            cover.set_content_fit(Gtk.ContentFit.COVER)
            cover.set_size_request(320, 180)
            cover.set_can_shrink(True)
            cover.add_css_class("hero-cover")
        else:
            cover = Gtk.Image(icon_name="applications-games-symbolic", pixel_size=96)
            cover.set_size_request(320, 180)
            cover.add_css_class("hero-cover")

        title = Gtk.Label(label=game.name, css_classes=["hero-title"], xalign=0)
        title.set_ellipsize(3)

        badges = Gtk.Box(spacing=6, halign=Gtk.Align.START)
        for text in [b for b in [game.engine, f"{game.version}", " · ".join(game.abis)] if b]:
            badges.append(make_badge(text))

        launch = Gtk.Button(label="Launch", css_classes=["suggested-action", "pill"],
                            halign=Gtk.Align.START, margin_top=6)
        launch.connect("clicked", self._on_launch)
        self.launch_button = launch

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        text.append(title)
        text.append(badges)
        text.append(launch)

        hero = Gtk.Box(spacing=24, margin_top=24, margin_bottom=12,
                       margin_start=24, margin_end=24)
        hero.append(cover)
        hero.append(text)
        clamp = Adw.Clamp(maximum_size=900, child=hero)
        return clamp

    def _build_prefs(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()
        game = self.game

        about = Adw.PreferencesGroup(title="Game")
        about.add(self._info_row("Package", game.package))
        about.add(self._info_row("Version", f"{game.version} (code {game.version_code})"))
        about.add(self._info_row("Engine", game.engine))
        about.add(self._info_row("Graphics", game.graphics))
        about.add(self._info_row("Library ABIs", ", ".join(game.abis) or "none"))
        about.add(self._info_row("Download size", human_size(game.size)))
        about.add(self._info_row("Source", Path(game.source).name or "missing"))

        self.status_row = Adw.ActionRow(title="Game process",
                                        subtitle=processes.describe(game.package))
        self.stop_button = Gtk.Button(label="Stop", valign=Gtk.Align.CENTER)
        self.stop_button.add_css_class("destructive-action")
        self.stop_button.connect("clicked", self._on_stop)
        self.stop_button.set_visible(processes.is_running(game.package))
        self.status_row.add_suffix(self.stop_button)
        about.add(self.status_row)

        assets_row = Adw.ActionRow(title="Textures and models",
                                   subtitle="Look at the exported assets")
        assets_button = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        assets_button.connect("clicked", self._on_assets)
        assets_row.add_suffix(assets_button)
        assets_row.set_activatable_widget(assets_button)
        about.add(assets_row)

        log = processes.log_path(game.package)
        log_row = Adw.ActionRow(title="Session log")
        if log is not None:
            age = max(0, int(time.time() - log.stat().st_mtime))
            log_row.set_subtitle(f"Last written {describe_age(age)}")
            open_button = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
            open_button.connect("clicked", lambda _b: open_path(log))
            log_row.add_suffix(open_button)
            log_row.set_activatable_widget(open_button)
        else:
            log_row.set_subtitle("No session yet")
        about.add(log_row)
        files_row = Adw.ActionRow(title="Game files",
                                   subtitle="Extract the APK and OBB from the XAPK")
        extract = Gtk.Button(label="Extract", valign=Gtk.Align.CENTER)
        extract.connect("clicked", self._on_extract)
        files_row.add_suffix(extract)
        files_row.set_activatable_widget(extract)
        about.add(files_row)
        page.add(about)

        page.add(self._build_storage_group())

        for group in inputmap.GROUPS:
            pref_group = Adw.PreferencesGroup(
                title=group["title"],
                description=group["subtitle"],
            )
            for action, label in group["actions"]:
                binding = game.game_input.get(group["id"], {}).get(action, "")
                row = Adw.ActionRow(title=label, activatable=True)
                key = Gtk.Label(label=inputmap.label_for(binding) if binding else "Unset")
                key.add_css_class("keycap")
                if not binding:
                    key.add_css_class("unset")
                row.add_suffix(key)
                row.set_activatable_widget(key)
                row.connect("activated", self._on_rebind, group["id"], action, key)
                self.bind_labels[(group["id"], action)] = key
                pref_group.add(row)
            page.add(pref_group)

        mouse = Adw.PreferencesGroup(title="Mouse", description="Look controls on foot and in vehicles")
        capture = Adw.SwitchRow(
            title="Capture mouse in a world scene",
            subtitle="Grab the pointer only when the player is in the game. "
                     "Menus, the phone and the editor keep the normal pointer.",
            active=bool(game.settings.get("capture_mouse", True)))
        capture.connect("notify::active", self._on_setting, "capture_mouse")
        mouse.add(capture)

        free_row = Adw.ActionRow(
            title="Free the mouse while playing",
            subtitle="Press F9 or the middle mouse button. A click in the game window takes it back.")
        mouse.add(free_row)

        self.input_row = Adw.ActionRow(title="Input status", subtitle="Not started")
        mouse.add(self.input_row)

        sensitivity = Adw.SpinRow.new_with_range(0.2, 3.0, 0.05)
        sensitivity.set_title("Sensitivity")
        sensitivity.set_digits(2)
        sensitivity.set_value(float(game.settings.get("sensitivity", 1.0)))
        sensitivity.connect("notify::value", self._on_setting, "sensitivity")
        mouse.add(sensitivity)

        invert = Adw.SwitchRow(title="Invert vertical look",
                               active=bool(game.settings.get("invert_y", False)))
        invert.connect("notify::active", self._on_setting, "invert_y")
        mouse.add(invert)

        pad = Adw.SwitchRow(
            title="Virtual gamepad for mouse look",
            subtitle="The game ignores mouse look until it sees a right stick. "
                     "Left click fires, right click turns aim on and off.",
            active=bool(game.settings.get("gamepad", True)))
        pad.connect("notify::active", self._on_setting, "gamepad")
        mouse.add(pad)

        pad_sensitivity = Adw.SpinRow.new_with_range(0.2, 3.0, 0.05)
        pad_sensitivity.set_title("Look sensitivity (pad)")
        pad_sensitivity.set_digits(2)
        pad_sensitivity.set_value(float(game.settings.get("gamepad_sensitivity", 1.0)))
        pad_sensitivity.connect("notify::value", self._on_setting, "gamepad_sensitivity")
        mouse.add(pad_sensitivity)

        test = Adw.ActionRow(title="Test the virtual pad",
                             subtitle="Create it, move it, and read it back")
        test_button = Gtk.Button(label="Test", valign=Gtk.Align.CENTER)
        test_button.connect("clicked", self._on_test_pad)
        test.add_suffix(test_button)
        test.set_activatable_widget(test_button)
        mouse.add(test)
        page.add(mouse)

        display = Adw.PreferencesGroup(
            title="Display",
            description="Render size. Smaller is faster; the game scales to the window.",
        )
        resolution = Adw.ComboRow(title="Render resolution")
        options = Gtk.StringList()
        for _value, label in inputmap.RESOLUTIONS:
            options.append(label)
        resolution.set_model(options)
        current = str(game.settings.get("resolution", "540"))
        values = [value for value, _label in inputmap.RESOLUTIONS]
        resolution.set_selected(values.index(current) if current in values else 1)
        resolution.connect("notify::selected", self._on_resolution)
        display.add(resolution)
        page.add(display)

        run_group = Adw.PreferencesGroup(title="Runtime")
        for backend in runtime.backends(game):
            row = Adw.ActionRow(title=backend.name, subtitle=backend.reason)
            if backend.id == "translator" and not backend.available:
                if setup.is_installed():
                    retry = Gtk.Button(label="Refresh", valign=Gtk.Align.CENTER)
                    retry.connect("clicked", lambda _b: self.rebuild())
                    row.add_suffix(retry)
                    row.set_activatable_widget(retry)
                else:
                    install = Gtk.Button(label="Install", valign=Gtk.Align.CENTER,
                                         css_classes=["suggested-action"])
                    install.connect("clicked", self._on_install_bifrost)
                    row.add_suffix(install)
                    row.set_activatable_widget(install)
            else:
                state = Gtk.Label(label="Ready" if backend.available else "Unavailable")
                state.add_css_class("badge")
                row.add_suffix(state)
            run_group.add(row)
        page.add(run_group)
        return page

    def _build_storage_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="Storage",
            description="The game's Android folders live in your library",
        )
        try:
            tree = storage.ensure(self.game)
        except OSError as exc:
            group.add(Adw.ActionRow(title="Could not create folders", subtitle=str(exc)))
            return group

        for title, android_path, key in (
            ("Private data", f"/data/data/{self.game.package}", "internal"),
            ("External storage", f"Android/data/{self.game.package}", "external_data"),
            ("OBB", f"Android/obb/{self.game.package}", "external_obb"),
        ):
            row = Adw.ActionRow(title=title, subtitle=android_path, activatable=True)
            open_button = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER,
                                     tooltip_text="Open folder")
            open_button.connect("clicked", self._on_open_dir, tree[key])
            row.add_suffix(open_button)
            row.set_activatable_widget(open_button)
            group.add(row)

        place = Adw.ActionRow(title="Place OBB", subtitle="Put the OBB where the game finds it")
        place_button = Gtk.Button(label="Place", valign=Gtk.Align.CENTER)
        place_button.connect("clicked", self._on_place_obb)
        place.add_suffix(place_button)
        place.set_activatable_widget(place_button)
        group.add(place)
        return group

    def _on_install_bifrost(self, _button) -> None:
        SetupDialog(self.get_root(), on_done=self.rebuild)

    def _on_open_dir(self, _button, path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        Gtk.show_uri(self.get_root(), path.as_uri(), Gdk.CURRENT_TIME)

    def _on_place_obb(self, _button) -> None:
        try:
            results = storage.place_obbs(self.game)
        except OSError as exc:
            self.toasts.add_toast(Adw.Toast(title=f"Could not place OBB: {exc}"))
            return
        if results:
            places = {item["target"].parent for item in results}
            self.toasts.add_toast(Adw.Toast(
                title=f"OBB ready in {len(places)} place{'s' if len(places) != 1 else ''}"))
        else:
            self.toasts.add_toast(Adw.Toast(title="No OBB found. Use Extract first."))

    def _info_row(self, title: str, value: str) -> Adw.ActionRow:
        row = Adw.ActionRow(title=title, subtitle=value or "—")
        row.set_subtitle_selectable(True)
        return row

    # -- actions ----------------------------------------------------------

    def _on_rebind(self, _row, group_id: str, action: str, label: Gtk.Label) -> None:
        from gi.repository import Gdk

        def picked(binding: str) -> None:
            self.game.game_input.setdefault(group_id, {})[action] = binding
            self.game.save()
            label.set_label(inputmap.label_for(binding))
            label.remove_css_class("unset")

        KeyDialog(self.get_root(), inputmap.label_for(action), picked)

    def _on_test_pad(self, _button) -> None:
        from . import gamepad

        def work() -> None:
            try:
                ok = gamepad.self_test() == 0
                text = "Virtual pad works" if ok else "The pad did not answer"
            except OSError as exc:
                text = f"No pad: {exc.strerror or exc}"
            GLib.idle_add(lambda: self.toasts.add_toast(Adw.Toast(title=text)))

        threading.Thread(target=work, daemon=True).start()

    def _on_resolution(self, row, _pspec) -> None:
        index = row.get_selected()
        if 0 <= index < len(inputmap.RESOLUTIONS):
            self.game.settings["resolution"] = inputmap.RESOLUTIONS[index][0]
            self.game.save()
            self.toasts.add_toast(Adw.Toast(title="Render size applies on the next launch"))

    def _on_setting(self, row, _pspec, key: str) -> None:
        if key == "sensitivity":
            self.game.settings[key] = round(row.get_value(), 2)
        else:
            self.game.settings[key] = bool(row.get_active())
        self.game.save()

    def _on_reset(self, *_args) -> None:
        self.game.game_input = inputmap.defaults()
        self.game.settings = inputmap.settings_merged(None)
        self.game.save()
        self.toasts.add_toast(Adw.Toast(title="Bindings reset to defaults"))
        self.rebuild()

    def rebuild(self) -> None:
        self.bind_labels.clear()
        self.toasts.set_child(self._build_body())

    def _on_remove(self, *_args) -> None:
        dialog = Adw.MessageDialog(
            transient_for=self.get_root(),
            heading=f"Remove {self.game.name}?",
            body="The game leaves your library. The XAPK file stays on disk.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def done(d, result) -> None:
            if d.choose_finish(result) == "remove":
                shutil.rmtree(self.game.dir, ignore_errors=True)
                self.window.nav.pop()
                self.window.library_page.reload()
                self.window.library_page.toast(f"{self.game.name} removed")

        dialog.choose(None, done)
        dialog.present()

    def _on_extract(self, _button) -> None:
        self.toasts.add_toast(Adw.Toast(title="Extracting game files…", timeout=3))
        game = self.game
        page = self

        def work() -> None:
            try:
                written = extract_payload(game)
                msg = (f"Extracted {len(written['apks'])} APK"
                       f"{'s' if len(written['apks']) != 1 else ''} and "
                       f"{len(written['obbs'])} OBB"
                       f"{'s' if len(written['obbs']) != 1 else ''}")
                err = False
            except Exception as exc:  # noqa: BLE001
                msg = f"Extract failed: {exc}"
                err = True
            GLib.idle_add(lambda: page.toasts.add_toast(Adw.Toast(title=msg, timeout=2 if err else 4)))

        threading.Thread(target=work, daemon=True).start()

    def _on_launch(self, _button) -> None:
        game = self.game
        running = processes.find(game.package)
        if running:
            self.toasts.add_toast(Adw.Toast(
                title=f"The game is already running (PID {running[0].pid})"))
            self._poll_process()
            return
        backend = runtime.recommend(game)
        cmd = runtime.launch_command(backend, game)
        if not cmd:
            self._show_blocked(
                f"{backend.name} cannot run this build yet.",
                backend.reason,
            )
            return

        def spawn() -> None:
            try:
                note = runtime.prepare(backend, game)
                launcher = Gio.SubprocessLauncher(flags=Gio.SubprocessFlags.NONE)
                for name, value in runtime.launch_env(backend).items():
                    launcher.setenv(name, value, True)
                launcher.spawnv(cmd)
                self.toasts.add_toast(Adw.Toast(
                    title=note or f"Starting with {backend.name}…", timeout=4))
            except GLib.Error as exc:
                self._show_blocked(f"Could not start: {exc.message}", backend.reason)

        # The pad must exist before the emulator looks for controllers, and
        # the node appears a moment after the helper starts. Wait for it.
        self._start_pad(game, spawn)

    def _on_assets(self, _button) -> None:
        from .viewer import AssetsPage

        self.window.nav.push(AssetsPage(self.game))

    def _poll_process(self) -> bool:
        """Show whether the game runs, refreshed every couple of seconds."""
        items = processes.find(self.game.package)
        running = bool(items)
        if self.status_row is not None:
            self.status_row.set_subtitle(processes.describe(self.game.package, items))
        if self.input_row is not None:
            self.input_row.set_subtitle(describe_input(runtime.pad_status(self.game), running))
        if self.stop_button is not None:
            self.stop_button.set_visible(running)
        if self.launch_button is not None:
            self.launch_button.set_label("Running" if running else "Launch")
            self.launch_button.set_sensitive(not running)
        return True

    def _stop_polling(self, *_args) -> None:
        self._stop_pad()
        if self._poll_source:
            GLib.source_remove(self._poll_source)
            self._poll_source = 0

    def _start_pad(self, game, then) -> None:
        """Run the pad beside the game, then continue once the kernel has it."""
        self._stop_pad()
        prepared = runtime.gamepad_command(game)
        if prepared is None:
            then()
            return
        try:
            prepared.ready.unlink()
        except OSError:
            pass
        try:
            launcher = Gio.SubprocessLauncher(flags=Gio.SubprocessFlags.NONE)
            for name, value in prepared.env.items():
                launcher.setenv(name, value, True)
            self._pad_process = launcher.spawnv(prepared.command)
        except GLib.Error as exc:
            self._pad_process = None
            self.toasts.add_toast(Adw.Toast(
                title=f"Virtual pad did not start: {exc.message}", timeout=5))
            then()
            return

        def wait(tries: int) -> bool:
            if prepared.ready.exists():
                self.toasts.add_toast(Adw.Toast(title="Virtual pad ready", timeout=2))
                then()
                return False
            if tries >= 40:
                self.toasts.add_toast(Adw.Toast(
                    title="The pad did not answer; starting the game anyway", timeout=5))
                then()
                return False
            return True

        GLib.timeout_add(100, wait, 1)

    def _stop_pad(self) -> None:
        process = self._pad_process
        self._pad_process = None
        if process is None:
            return
        try:
            process.force_exit()
        except GLib.Error:
            pass

    def _on_stop(self, _button) -> None:
        self._stop_pad()
        self.stop_button.set_sensitive(False)
        package = self.game.package
        page = self

        def work() -> None:
            count = processes.stop(package)
            GLib.idle_add(page._after_stop, count)

        threading.Thread(target=work, daemon=True).start()

    def _after_stop(self, count: int) -> None:
        if self.stop_button is not None:
            self.stop_button.set_sensitive(True)
        self.toasts.add_toast(Adw.Toast(
            title="Game stopped" if count else "The game is not running"))
        self._poll_process()

    def _show_blocked(self, heading: str, detail: str) -> None:
        host = runtime.host_abi()
        abis = ", ".join(self.game.abis) or "unknown"
        if host not in self.game.abis:
            detail = (f"{detail}\n\nThe game ships {abis} code. This machine is {host}. "
                      "You can use an ARM64 translator (bifrost-emu), Waydroid, "
                      "or a native loader on an ARM64 machine.")
        if not runtime.package_file(self.game):
            detail += "\n\nExtract the game files first, on the game page."
        dialog = Adw.MessageDialog(transient_for=self.get_root(), heading=heading, body=detail)
        dialog.add_response("close", "Close")
        dialog.set_default_response("close")
        dialog.set_close_response("close")
        dialog.present()


class LibraryPage(Adw.NavigationPage):
    def __init__(self, window: "MainWindow"):
        super().__init__(title="Games")
        self.window = window
        self.games: list[Game] = load_library()

        header = Gtk.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Games"))
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add game from XAPK",
                         css_classes=["suggested-action"])
        add.connect("clicked", self._on_add)
        header.pack_start(add)

        app_menu = Gio.Menu()
        app_menu.append("About LAC Linux", "app.about")
        app_menu.append("Quit", "app.quit")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=app_menu))

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(header)
        self.toasts = Adw.ToastOverlay()
        outer.append(self.toasts)
        self.set_child(outer)
        self.reload()

    def toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=text))

    def reload(self) -> None:
        self.games = load_library()
        if not self.games:
            status = Adw.StatusPage(
                title="No games",
                description="Add an XAPK to start. Los Angeles Crimes is supported.",
                icon_name="applications-games-symbolic",
            )
            button = Gtk.Button(label="Add game", halign=Gtk.Align.CENTER,
                                css_classes=["pill", "suggested-action"])
            button.connect("clicked", self._on_add)
            status.set_child(button)
            self.toasts.set_child(status)
            return

        flow = Gtk.FlowBox(valign=Gtk.Align.START, selection_mode=Gtk.SelectionMode.NONE,
                           max_children_per_line=6, min_children_per_line=1,
                           homogeneous=True, column_spacing=18, row_spacing=18,
                           margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        for game in self.games:
            flow.append(self._card(game))
        clamp = Adw.Clamp(maximum_size=1100, child=flow)
        scroller = Gtk.ScrolledWindow(vexpand=True, hexpand=True,
                                      child=clamp, propagate_natural_height=True)
        self.toasts.set_child(scroller)

    def _card(self, game: Game) -> Gtk.Widget:
        button = Gtk.Button(css_classes=["flat", "game-card"], valign=Gtk.Align.START)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        if game.icon_path.is_file():
            pic = Gtk.Picture.new_for_filename(str(game.icon_path))
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_can_shrink(True)
            pic.set_size_request(200, 112)
            pic.add_css_class("cover")
            box.append(pic)
        else:
            placeholder = Gtk.Image(icon_name="applications-games-symbolic", pixel_size=56)
            placeholder.set_size_request(200, 112)
            placeholder.add_css_class("cover")
            box.append(placeholder)

        name = Gtk.Label(label=game.name, xalign=0, css_classes=["card-name"])
        name.set_ellipsize(3)
        parts = ["Android", game.version, ", ".join(game.abis)]
        running = processes.find(game.package)
        if running:
            parts.append("Running")
        subtitle = Gtk.Label(
            label=" · ".join(part for part in parts if part),
            xalign=0, css_classes=["muted"], ellipsize=3,
        )
        box.append(name)
        box.append(subtitle)
        button.set_child(box)
        button.connect("clicked", lambda _b: self.window.open_game(game))
        return button

    def _on_add(self, _button) -> None:
        dialog = Gtk.FileDialog(title="Choose an XAPK or APK")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        for label, pattern in (("XAPK / APK", "*.xapk"), ("XAPK / APK", "*.apk")):
            filt = Gtk.FileFilter()
            filt.set_name(label)
            filt.add_pattern(pattern)
            filters.append(filt)
        dialog.set_filters(filters)
        dialog.set_default_filter(filters.get_item(0))

        def done(d, result) -> None:
            try:
                gfile = d.open_finish(result)
            except GLib.Error:
                return
            path = Path(gfile.get_path())
            self._import(path)

        dialog.open(self.get_root(), None, done)

    def _import(self, path: Path) -> None:
        self.get_root().set_cursor_from_name("progress")
        try:
            game = inspect_xapk(path)
        except Exception as exc:  # noqa: BLE001
            self.get_root().set_cursor(None)
            dialog = Adw.MessageDialog(transient_for=self.get_root(),
                                       heading="Could not add this file", body=str(exc))
            dialog.add_response("close", "Close")
            dialog.present()
            return
        self.get_root().set_cursor(None)
        self.reload()
        self.toast(f"Added {game.name}")


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_default_size(1040, 700)
        self.set_size_request(760, 500)
        self.set_title(APP_NAME)
        self.nav = Adw.NavigationView()
        self.set_content(self.nav)
        self.library_page = LibraryPage(self)
        self.nav.push(self.library_page)

    def open_game(self, game: Game) -> None:
        self.nav.push(GamePage(self, game))


def about_dialog(parent) -> Adw.AboutDialog:
    dialog = Adw.AboutDialog(
        application_name=APP_NAME,
        application_icon="applications-games-symbolic",
        developer_name="Uzair Mughal",
        version=VERSION,
        website="https://github.com/uzairdeveloper223/LAC-Linux",
        issue_url="https://github.com/uzairdeveloper223/LAC-Linux/issues",
        comments="An open-source GTK client for Los Angeles Crimes on Linux.",
        license_type=Gtk.License.GPL_3_0,
    )
    return dialog
