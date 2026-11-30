"""GTK settings window for the cooler dashboard."""

from pathlib import Path

from dashboard import Dashboard, color, describe_monitor, find_monitor
from gi.repository import Gio, GLib, Gtk, Pango
from preferences import (
    MAX_INTERVAL,
    MIN_INTERVAL,
    SLIDE_EXTENSIONS,
    SLIDE_FITS,
    Preferences,
    Theme,
    autostart_enabled,
    save_preferences,
    set_autostart,
    slide_paths,
)


THEME_FIELDS = (
    ("background", "Background"),
    ("foreground", "Foreground"),
    ("values", "Metric values"),
    ("titles", "Page titles"),
)


def label(text, style=None):
    widget = Gtk.Label(label=text, xalign=0)
    if style:
        widget.add_css_class(style)
    return widget


def button(text, callback, style=None):
    widget = Gtk.Button(label=text)
    widget.connect("clicked", callback)
    if style:
        widget.add_css_class(style)
    return widget


def section(container, title):
    group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    group.append(label(title, "heading"))
    container.append(group)
    return group


def field(container, title, control, *, wide=False):
    row = Gtk.Box(spacing=16)
    caption = label(title)
    caption.set_mnemonic_widget(control)
    caption.set_hexpand(not wide)
    row.append(caption)
    control.set_hexpand(wide)
    row.append(control)
    container.append(row)


class SettingsWindow(Gtk.ApplicationWindow):
    def __init__(self, app, display, preferences, warning=""):
        super().__init__(application=app, title="Perf Monitor Screen Settings")
        self.set_default_size(660, 740)
        self.set_size_request(420, 330)
        header = Gtk.HeaderBar()
        self.set_titlebar(header)
        self.display = display
        self.monitor_model = display.get_monitors()
        self.monitor_ids = []
        self.sources = list(preferences.slides)
        self.file_cancel = Gio.Cancellable()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(root)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        root.append(scroll)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22,
                       margin_top=22, margin_bottom=22, margin_start=24, margin_end=24)
        scroll.set_child(body)

        display_section = section(body, "Display and rotation")
        self.monitor_select = Gtk.DropDown()
        self.populate_monitors(preferences.monitor)
        field(display_section, "Monitor", self.monitor_select, wide=True)

        self.interval = Gtk.SpinButton.new_with_range(MIN_INTERVAL, MAX_INTERVAL, 0.5)
        self.interval.set_digits(3)
        self.interval.set_numeric(True)
        self.interval.set_value(preferences.interval)
        field(display_section, "Seconds per page", self.interval)

        self.fit = Gtk.DropDown.new_from_strings(["Fit entire image", "Crop to fill"])
        self.fit.set_selected(SLIDE_FITS.index(preferences.slide_fit))
        field(display_section, "Slide fit", self.fit)

        theme_section = section(body, "Dashboard colors")
        color_grid = Gtk.Grid(column_homogeneous=True, column_spacing=20, row_spacing=8)
        theme_section.append(color_grid)
        self.colors = {}
        for index, (name, title) in enumerate(THEME_FIELDS):
            dialog = Gtk.ColorDialog(title=title, with_alpha=False)
            picker = Gtk.ColorDialogButton.new(dialog)
            picker.set_rgba(color(getattr(preferences.theme, name)))
            slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            caption = label(title)
            caption.set_mnemonic_widget(picker)
            slot.append(caption)
            picker.set_halign(Gtk.Align.START)
            slot.append(picker)
            color_grid.attach(slot, index % 2, index // 2, 1, 1)
            self.colors[name] = picker

        slides_section = section(body, "Custom slides")
        self.slide_list = Gtk.ListBox()
        self.slide_list.add_css_class("boxed-list")
        placeholder = label("Add images or folders to play after the hardware pages.", "dim-label")
        placeholder.set_wrap(True)
        placeholder.set_margin_start(10)
        placeholder.set_margin_end(10)
        self.slide_list.set_placeholder(placeholder)
        self.slide_list.connect("row-selected", self.update_slide_actions)
        slide_scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_height=85,
            max_content_height=180, propagate_natural_height=True,
        )
        slide_scroll.set_child(self.slide_list)
        slides_section.append(slide_scroll)

        slide_buttons = Gtk.Box(spacing=6)
        slide_buttons.append(button("Add images…", lambda _button: self.choose_slides(folder=False)))
        slide_buttons.append(button("Add folder…", lambda _button: self.choose_slides(folder=True)))
        self.move_up = button("↑", lambda _button: self.move_slide(-1))
        self.move_up.set_tooltip_text("Move the selected source earlier")
        self.move_down = button("↓", lambda _button: self.move_slide(1))
        self.move_down.set_tooltip_text("Move the selected source later")
        self.remove = button("Remove", self.remove_slide)
        for action in (self.move_up, self.move_down, self.remove):
            slide_buttons.append(action)
        slides_section.append(slide_buttons)
        self.populate_slides()

        startup_section = section(body, "Startup and hardware")
        self.login = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.login_readable = True
        try:
            self.login.set_active(autostart_enabled())
        except (OSError, ValueError) as error:
            self.login_readable = False
            self.login.set_sensitive(False)
            warning = f"{warning}\nCould not read login settings: {error}".strip()
        field(startup_section, "Launch fullscreen at login", self.login)

        self.gpu = Gtk.Entry(placeholder_text="Automatic")
        self.gpu.set_text(preferences.gpu or "")
        self.gpu.set_tooltip_text("Optional PCI address, for example 0000:01:00.0")
        field(startup_section, "GPU PCI address", self.gpu, wide=True)

        root.append(Gtk.Separator())
        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12,
                         margin_bottom=12, margin_start=24, margin_end=24)
        root.append(footer)
        self.status = label("", "dim-label")
        self.status.set_wrap(True)
        self.status.set_max_width_chars(70)
        footer.append(self.status)
        self.show_status(warning)

        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        actions.append(button("Save settings", self.save_settings))
        actions.append(button("Preview", lambda _button: self.launch(windowed=True)))
        actions.append(button("Launch fullscreen", lambda _button: self.launch(windowed=False),
                              "suggested-action"))
        footer.append(actions)

        for widget, signal in (
            (self.monitor_select, "notify::selected"),
            (self.interval, "value-changed"),
            (self.fit, "notify::selected"),
            (self.login, "notify::active"),
            (self.gpu, "changed"),
            *((picker, "notify::rgba") for picker in self.colors.values()),
        ):
            widget.connect(signal, self.clear_status)
        self.monitor_connection = self.monitor_model.connect("items-changed", self.monitors_changed)
        self.connect("close-request", self.close_settings)
        self.present()

    def populate_monitors(self, selection):
        labels = ["Automatic"]
        monitor_ids = [None]
        selected = 0
        for index, monitor in enumerate(self.monitor_model, start=1):
            connector = monitor.get_connector()
            labels.append(describe_monitor(monitor))
            monitor_ids.append(connector or str(index))
            if selection is not None and selection in (str(index), connector):
                selected = index
        if selection is not None and selected == 0:
            selected = len(labels)
            labels.append(f"{selection} (disconnected)")
            monitor_ids.append(selection)
        self.monitor_ids = monitor_ids
        self.monitor_select.set_model(Gtk.StringList.new(labels))
        self.monitor_select.set_selected(selected)

    def selected_monitor(self):
        index = self.monitor_select.get_selected()
        return self.monitor_ids[index] if index < len(self.monitor_ids) else None

    def monitors_changed(self, *_args):
        self.populate_monitors(self.selected_monitor())

    def populate_slides(self, selected=None):
        while (row := self.slide_list.get_row_at_index(0)) is not None:
            self.slide_list.remove(row)
        for path in self.sources:
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                              margin_top=7, margin_bottom=7, margin_start=10, margin_end=10)
            name = path.name or str(path)
            title = label(f"{name} (folder)" if path.is_dir() else name)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            location = label(str(path.parent), "dim-label")
            location.set_ellipsize(Pango.EllipsizeMode.START)
            content.append(title)
            content.append(location)
            content.set_tooltip_text(str(path))
            self.slide_list.append(content)
        row = self.slide_list.get_row_at_index(selected) if selected is not None else None
        if row is not None:
            self.slide_list.select_row(row)
        self.update_slide_actions(self.slide_list, row)

    def update_slide_actions(self, _list, row):
        index = row.get_index() if row is not None else -1
        self.move_up.set_sensitive(index > 0)
        self.move_down.set_sensitive(0 <= index < len(self.sources) - 1)
        self.remove.set_sensitive(index >= 0)

    def move_slide(self, offset):
        row = self.slide_list.get_selected_row()
        if row is None:
            return
        index = row.get_index()
        target = index + offset
        if 0 <= target < len(self.sources):
            self.sources[index], self.sources[target] = self.sources[target], self.sources[index]
            self.populate_slides(target)
            self.clear_status()

    def remove_slide(self, _button):
        row = self.slide_list.get_selected_row()
        if row is None:
            return
        index = row.get_index()
        self.sources.pop(index)
        selected = min(index, len(self.sources) - 1) if self.sources else None
        self.populate_slides(selected)
        self.clear_status()

    def choose_slides(self, *, folder):
        dialog = Gtk.FileDialog(modal=True)
        if folder:
            dialog.set_title("Add slide folder")
            dialog.select_folder(self, self.file_cancel, self.slides_chosen, True)
        else:
            dialog.set_title("Add slide images")
            file_filter = Gtk.FileFilter(name="Supported images")
            for suffix in sorted(SLIDE_EXTENSIONS):
                file_filter.add_suffix(suffix[1:])
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(file_filter)
            dialog.set_filters(filters)
            dialog.open_multiple(self, self.file_cancel, self.slides_chosen, False)

    def slides_chosen(self, dialog, result, folder):
        try:
            files = [dialog.select_folder_finish(result)] if folder else list(dialog.open_multiple_finish(result))
        except GLib.Error as error:
            if not (error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED)
                    or error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED)
                    or self.file_cancel.is_cancelled()):
                self.show_status(error.message, error=True)
            return
        if self.file_cancel.is_cancelled():
            return
        paths = [file.get_path() for file in files]
        if None in paths:
            self.show_status("Choose images or folders stored on this computer.", error=True)
            return
        added = list(dict.fromkeys(Path(path) for path in paths if Path(path) not in self.sources))
        if added:
            selection = len(self.sources)
            self.sources.extend(added)
            self.populate_slides(selection)
        self.clear_status()

    def get_preferences(self):
        self.interval.update()
        colors = {}
        for name, picker in self.colors.items():
            rgba = picker.get_rgba()
            channels = (rgba.red, rgba.green, rgba.blue)
            colors[name] = "#" + "".join(f"{round(channel * 255):02X}" for channel in channels)
        return Preferences(
            monitor=self.selected_monitor(),
            interval=self.interval.get_value(),
            slides=tuple(self.sources),
            slide_fit=SLIDE_FITS[self.fit.get_selected()],
            gpu=self.gpu.get_text().strip() or None,
            theme=Theme(**colors),
        )

    def save_settings(self, _button):
        try:
            preferences = self.get_preferences()
            save_preferences(preferences)
        except (OSError, ValueError) as error:
            self.show_status(f"Could not save settings. {error}", error=True)
            return
        if self.login_readable:
            try:
                set_autostart(self.login.get_active())
            except (OSError, ValueError) as error:
                self.show_status(f"Settings saved. Could not update launch at login. {error}", error=True)
                return
        self.show_status("Settings saved.")

    def launch(self, *, windowed):
        try:
            preferences = self.get_preferences()
            target = None if windowed else find_monitor(self.display, preferences.monitor)
            paths = slide_paths(preferences.slides)
        except (OSError, ValueError) as error:
            self.show_status(str(error), error=True)
            return
        self.clear_status()
        app = self.get_application()
        for window in app.get_windows():
            if isinstance(window, Dashboard):
                window.close()
        Dashboard(app, self.display, target, preferences, paths, windowed=windowed)

    def show_status(self, message, *, error=False):
        self.status.set_label(message)
        self.status.set_visible(bool(message))
        if error:
            self.status.add_css_class("error")
        else:
            self.status.remove_css_class("error")

    def clear_status(self, *_args):
        self.show_status("")

    def close_settings(self, _window):
        self.monitor_model.disconnect(self.monitor_connection)
        self.file_cancel.cancel()
        return False
