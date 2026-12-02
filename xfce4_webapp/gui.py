"""GTK 3 manager window (GTK 3 is the toolkit XFCE itself uses)."""

from __future__ import annotations

import os
import sys
import threading
from html import escape

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from . import browsers, desktop, extensions, icons, manager, paths  # noqa: E402
from .desktop import WebApp  # noqa: E402
from .manager import WebAppError  # noqa: E402

APPLICATION_ID = "io.github.xfce4_webapp"
ICON_SIZE = 48


def _pixbuf_from_file(icon: str, size: int):
    try:
        if icon and os.path.isabs(icon):
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(icon, size, size, True)
        return Gtk.IconTheme.get_default().load_icon(
            icon or desktop.FALLBACK_ICON, size, Gtk.IconLookupFlags.FORCE_SIZE
        )
    except GLib.Error:
        try:
            return Gtk.IconTheme.get_default().load_icon(
                desktop.FALLBACK_ICON, size, Gtk.IconLookupFlags.FORCE_SIZE
            )
        except GLib.Error:
            return None


def _pixbuf_from_bytes(data: bytes, size: int):
    try:
        loader = GdkPixbuf.PixbufLoader()
        loader.set_size(size, size)
        loader.write(data)
        loader.close()
        return loader.get_pixbuf()
    except GLib.Error:
        return None


def _error(parent, title: str, detail: str) -> None:
    dialog = Gtk.MessageDialog(
        transient_for=parent, modal=True, message_type=Gtk.MessageType.ERROR,
        buttons=Gtk.ButtonsType.CLOSE, text=title,
    )
    dialog.format_secondary_text(detail)
    dialog.run()
    dialog.destroy()


class EditorDialog(Gtk.Dialog):
    """Add a new web app, or edit an existing one."""

    def __init__(self, parent: Gtk.Window, app: WebApp | None, on_saved):
        super().__init__(
            title="Edit Web App" if app else "Add Web App",
            transient_for=parent, modal=True, destroy_with_parent=True,
        )
        self.set_default_size(520, -1)
        self._app = app
        self._on_saved = on_saved
        self._icon: icons.IconData | None = None  # None: keep current / fetch automatically
        self._icon_chosen = False
        self._name_touched = app is not None
        self._setting_name = False
        self._fetched_url = app.url if app else ""
        self._seq = 0
        self._closed = False
        self.connect("destroy", lambda *_: setattr(self, "_closed", True))

        self.add_button("_Cancel", Gtk.ResponseType.CANCEL)
        self.add_button("_Save", Gtk.ResponseType.OK).get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.OK)
        self.connect("response", self._on_response)

        grid = Gtk.Grid(column_spacing=12, row_spacing=10, margin=16)
        self.get_content_area().add(grid)

        def label(text, row):
            lbl = Gtk.Label(label=text, xalign=1)
            lbl.get_style_context().add_class("dim-label")
            grid.attach(lbl, 0, row, 1, 1)

        # Address
        label("Address", 0)
        self.url_entry = Gtk.Entry(hexpand=True, placeholder_text="https://example.com")
        self.url_entry.connect("activate", self._start_fetch)
        self.url_entry.connect("focus-out-event", self._start_fetch)
        grid.attach(self.url_entry, 1, 0, 1, 1)
        fetch_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        fetch_btn.set_tooltip_text("Get name and icon from the website")
        fetch_btn.connect("clicked", lambda *_: self._start_fetch(force=True))
        grid.attach(fetch_btn, 2, 0, 1, 1)

        # Name
        label("Name", 1)
        self.name_entry = Gtk.Entry(hexpand=True, activates_default=True)
        self.name_entry.connect("changed", self._on_name_changed)
        grid.attach(self.name_entry, 1, 1, 2, 1)

        # Icon + fetch status
        label("Icon", 2)
        icon_row = Gtk.Box(spacing=10)
        self.icon_image = Gtk.Image()
        icon_btn = Gtk.Button(tooltip_text="Choose an image file")
        icon_btn.add(self.icon_image)
        icon_btn.connect("clicked", self._choose_icon)
        self.spinner = Gtk.Spinner()
        self.status = Gtk.Label(xalign=0, wrap=True, max_width_chars=40)
        self.status.get_style_context().add_class("dim-label")
        icon_row.pack_start(icon_btn, False, False, 0)
        icon_row.pack_start(self.spinner, False, False, 0)
        icon_row.pack_start(self.status, True, True, 0)
        grid.attach(icon_row, 1, 2, 2, 1)

        # Category
        label("Menu category", 3)
        self.category_combo = Gtk.ComboBoxText()
        for cat_id, cat_label in desktop.CATEGORIES.items():
            self.category_combo.append(cat_id, cat_label)
        self.category_combo.set_active_id(app.category if app else desktop.DEFAULT_CATEGORY)
        grid.attach(self.category_combo, 1, 3, 2, 1)

        # Browser
        label("Browser", 4)
        self.browser_combo = Gtk.ComboBoxText()
        installed = browsers.detect()
        for b in installed:
            self.browser_combo.append(b.id, b.label)
        if app and app.browser_id and app.browser_id not in {b.id for b in installed}:
            try:
                missing = browsers.get(app.browser_id)
                self.browser_combo.append(missing.id, f"{missing.label} (not installed)")
            except KeyError:
                pass
        if app and app.browser_id:
            self.browser_combo.set_active_id(app.browser_id)
        else:
            self.browser_combo.set_active(0)
        grid.attach(self.browser_combo, 1, 4, 2, 1)

        # Profile
        self.profile_check = Gtk.CheckButton(
            label="Separate profile (this app keeps its own logins and gets its own taskbar icon)"
        )
        self.profile_check.set_active(app.isolated if app else True)
        grid.attach(self.profile_check, 1, 5, 2, 1)

        # Vimium (on by default for new apps)
        vimium = extensions.VIMIUM
        self.vimium_check = Gtk.CheckButton(label=f"{vimium.label}: {vimium.description}")
        self.vimium_check.set_active(vimium.id in app.extensions if app else True)
        grid.attach(self.vimium_check, 1, 6, 2, 1)
        self.vimium_note = Gtk.Label(xalign=0, wrap=True, max_width_chars=60, selectable=True)
        self.vimium_note.get_style_context().add_class("dim-label")
        grid.attach(self.vimium_note, 1, 7, 2, 1)
        self.profile_check.connect("toggled", self._update_vimium_note)
        self.browser_combo.connect("changed", self._update_vimium_note)
        self.vimium_check.connect("toggled", self._update_vimium_note)

        if app:
            self.url_entry.set_text(app.url)
            self._set_name(app.name)
            self.icon_image.set_from_pixbuf(_pixbuf_from_file(app.icon, ICON_SIZE))
            self.status.set_text("Click the icon to choose another image.")
        else:
            self.icon_image.set_from_pixbuf(_pixbuf_from_file("", ICON_SIZE))
            self.status.set_text("Enter an address to fetch the site's name and icon.")
        if not installed:
            self.status.set_text("No supported browser found. Install Chromium, Chrome, Brave, Edge or Vivaldi.")
        self.show_all()
        self._update_vimium_note()

    def _update_vimium_note(self, *_):
        """Explain limits of the chosen browser/profile (Firefox toolbars, Vimium support)."""
        notes = []
        browser_id = self.browser_combo.get_active_id()
        try:
            browser = browsers.get(browser_id) if browser_id else None
        except KeyError:
            browser = None
        if browser:
            isolated = self.profile_check.get_active()
            if browser.engine == browsers.FIREFOX and not isolated:
                notes.append("Firefox can only hide its toolbars with a separate profile.")
            if self.vimium_check.get_active():
                profile = str(browser.profile_dir(self._app.slug if self._app else "<app>")) if isolated else ""
                reason = extensions.unavailable_reason(extensions.VIMIUM, browser, profile)
                if reason:
                    notes.append(reason)
        self.vimium_note.set_text("\n".join(notes))
        self.vimium_note.set_visible(bool(notes))

    # --- name -----------------------------------------------------------
    def _set_name(self, name: str) -> None:
        self._setting_name = True
        self.name_entry.set_text(name)
        self._setting_name = False

    def _on_name_changed(self, *_):
        if not self._setting_name:
            self._name_touched = bool(self.name_entry.get_text().strip())

    # --- fetching name + icon in the background -------------------------
    def _start_fetch(self, *_args, force: bool = False):
        try:
            url = manager.normalize_url(self.url_entry.get_text())
        except WebAppError:
            return False
        if url == self._fetched_url and not force:
            return False
        self._fetched_url = url
        self._seq += 1
        seq = self._seq
        self.spinner.start()
        self.status.set_text("Fetching name and icon...")
        threading.Thread(target=self._fetch_worker, args=(seq, url), daemon=True).start()
        return False

    def _fetch_worker(self, seq: int, url: str) -> None:
        site = icons.inspect_site(url)
        icon = icons.fetch_site_icon(url, site)
        GLib.idle_add(self._fetch_done, seq, url, site, icon)

    def _fetch_done(self, seq, url, site, icon):
        if self._closed or seq != self._seq:
            return False
        self.spinner.stop()
        if not self._name_touched:
            self._set_name(site.name or manager.default_name(url))
        if icon and not self._icon_chosen:
            self._icon = icon
            self.icon_image.set_from_pixbuf(_pixbuf_from_bytes(icon.data, ICON_SIZE))
        if site.error:
            self.status.set_text(site.error)
        elif icon:
            self.status.set_text("Found the site's icon. Click it to choose another image.")
        else:
            self.status.set_text("No icon found; a letter icon will be used.")
        return False

    def _choose_icon(self, *_):
        chooser = Gtk.FileChooserNative.new("Choose Icon", self, Gtk.FileChooserAction.OPEN, None, None)
        flt = Gtk.FileFilter()
        flt.set_name("Images")
        flt.add_pixbuf_formats()
        flt.add_mime_type("image/svg+xml")
        chooser.add_filter(flt)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            try:
                self._icon = icons.load_local_icon(chooser.get_filename())
                self._icon_chosen = True
                self.icon_image.set_from_pixbuf(_pixbuf_from_bytes(self._icon.data, ICON_SIZE))
                self.status.set_text("Using the chosen image.")
            except (OSError, ValueError) as e:
                self.status.set_text(str(e))
        chooser.destroy()

    # --- saving ---------------------------------------------------------
    def _on_response(self, _dialog, response):
        if response != Gtk.ResponseType.OK:
            self.destroy()
            return
        try:
            url = manager.normalize_url(self.url_entry.get_text())
        except WebAppError as e:
            self.status.set_text(str(e))
            return
        browser_id = self.browser_combo.get_active_id()
        if not browser_id:
            self.status.set_text("Choose a browser first.")
            return
        values = dict(
            name=self.name_entry.get_text().strip(),
            url=url,
            browser_id=browser_id,
            category=self.category_combo.get_active_id() or desktop.DEFAULT_CATEGORY,
            isolated=self.profile_check.get_active(),
            extension_ids=self._extension_ids(),
        )
        self.set_sensitive(False)
        self.spinner.start()
        self.status.set_text("Saving... (the first app with Vimium also downloads it)")
        self._seq += 1  # ignore any fetch still running
        icon = self._icon
        threading.Thread(target=self._save_worker, args=(values, icon), daemon=True).start()

    def _extension_ids(self) -> list[str]:
        others = [e for e in (self._app.extensions if self._app else []) if e != extensions.VIMIUM.id]
        return others + ([extensions.VIMIUM.id] if self.vimium_check.get_active() else [])

    def _save_worker(self, values, icon) -> None:
        try:
            if self._app:
                app = manager.update(self._app, icon=icon, **values)
            else:
                app = manager.add(values.pop("name") or None, values.pop("url"), icon=icon, **values)
            GLib.idle_add(self._save_done, app, None)
        except (WebAppError, OSError, ValueError) as e:
            GLib.idle_add(self._save_done, None, str(e))

    def _save_done(self, app, error):
        if self._closed:
            return False
        if error:
            self.set_sensitive(True)
            self.spinner.stop()
            self.status.set_text(error)
            return False
        self._on_saved(app)
        self.destroy()
        return False


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application):
        super().__init__(application=application, title="Web Apps")
        self.set_default_size(620, 480)
        self.set_icon_name(desktop.FALLBACK_ICON)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(box)

        toolbar = Gtk.Box(spacing=6, margin=8)
        add_btn = Gtk.Button.new_with_mnemonic("_Add Web App")
        add_btn.set_image(Gtk.Image.new_from_icon_name("list-add", Gtk.IconSize.BUTTON))
        add_btn.set_always_show_image(True)
        add_btn.connect("clicked", lambda *_: self.open_editor(None))
        toolbar.pack_start(add_btn, False, False, 0)
        hint = Gtk.Label(label="Web apps open without browser toolbars and appear in the menu.", xalign=0)
        hint.get_style_context().add_class("dim-label")
        hint.set_ellipsize(Pango.EllipsizeMode.END)
        toolbar.pack_start(hint, True, True, 6)
        box.pack_start(toolbar, False, False, 0)
        box.pack_start(Gtk.Separator(), False, False, 0)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.connect("row-activated", lambda _lb, row: self.launch(row.webapp))
        placeholder = Gtk.Label(label="No web apps yet.\nClick “Add Web App” to create one.", margin=40)
        placeholder.set_justify(Gtk.Justification.CENTER)
        placeholder.get_style_context().add_class("dim-label")
        placeholder.show()
        self.listbox.set_placeholder(placeholder)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.add(self.listbox)
        box.pack_start(scroller, True, True, 0)

        # Refresh when launchers change on disk (e.g. created from the command line).
        self._refresh_pending = False
        apps_dir = paths.applications_dir()
        apps_dir.mkdir(parents=True, exist_ok=True)
        self._monitor = Gio.File.new_for_path(str(apps_dir)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
        self._monitor.connect("changed", self._on_dir_changed)

        self.refresh()
        self.show_all()

    def _on_dir_changed(self, *_):
        if not self._refresh_pending:
            self._refresh_pending = True
            GLib.timeout_add(300, self._delayed_refresh)

    def _delayed_refresh(self):
        self._refresh_pending = False
        self.refresh()
        return False

    def refresh(self) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        for app in manager.list_apps():
            self.listbox.add(self._row(app))
        self.listbox.show_all()

    def _row(self, app: WebApp) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.webapp = app
        box = Gtk.Box(spacing=12, margin=8)
        box.pack_start(Gtk.Image.new_from_pixbuf(_pixbuf_from_file(app.icon, ICON_SIZE)), False, False, 0)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        name = Gtk.Label(xalign=0)
        name.set_markup(f"<b>{escape(app.name)}</b>")
        url = Gtk.Label(label=app.url, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        url.get_style_context().add_class("dim-label")
        text.pack_start(name, False, False, 0)
        text.pack_start(url, False, False, 0)
        box.pack_start(text, True, True, 0)

        for icon_name, tip, action in (
            ("media-playback-start-symbolic", "Open", self.launch),
            ("document-edit-symbolic", "Edit", self.open_editor),
            ("user-trash-symbolic", "Remove", self.confirm_remove),
        ):
            btn = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
            btn.set_tooltip_text(tip)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_valign(Gtk.Align.CENTER)
            btn.connect("clicked", lambda _b, a=action: a(app))
            box.pack_start(btn, False, False, 0)
        row.add(box)
        return row

    def open_editor(self, app: WebApp | None) -> None:
        if not browsers.detect() and app is None:
            _error(self, "No supported browser found",
                   "Install Chromium, Google Chrome, Brave, Microsoft Edge or Vivaldi first.")
            return
        EditorDialog(self, app, on_saved=lambda _app: self.refresh())

    def launch(self, app: WebApp) -> None:
        try:
            info = Gio.DesktopAppInfo.new_from_filename(str(app.path or manager.desktop_path(app.slug)))
            if info is None:
                raise WebAppError("launcher file is missing")
            info.launch([], None)
        except (GLib.Error, WebAppError):
            try:
                manager.launch(app)
            except WebAppError as e:
                _error(self, f"Could not open {app.name}", str(e))

    def confirm_remove(self, app: WebApp) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE, text=f"Remove “{app.name}”?",
        )
        dialog.format_secondary_text("Its launcher will disappear from the menu and the panel.")
        purge = None
        if app.profile and os.path.isdir(app.profile):
            purge = Gtk.CheckButton(label="Also delete its saved logins and data")
            dialog.get_message_area().pack_start(purge, False, False, 0)
            purge.show()
        dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("_Remove", Gtk.ResponseType.OK).get_style_context().add_class("destructive-action")
        response = dialog.run()
        purge_profile = bool(purge and purge.get_active())
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return
        try:
            manager.remove(app, purge_profile=purge_profile)
        except (WebAppError, OSError) as e:
            _error(self, f"Could not remove {app.name}", str(e))
        self.refresh()


class WebAppsApplication(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APPLICATION_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window = None

    def do_activate(self):
        if self.window is None:
            self.window = MainWindow(self)
        self.window.present()


def main() -> int:
    GLib.set_prgname("xfce4-webapp")
    GLib.set_application_name("Web Apps")
    return WebAppsApplication().run(sys.argv[:1])
