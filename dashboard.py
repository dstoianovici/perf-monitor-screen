"""GTK presentation and slideshow controls."""

import sys
from concurrent.futures import ThreadPoolExecutor

import gi
from PIL import Image, ImageOps

from hardware import HardwareMonitor, Sample
from preferences import Theme

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango


PAGES = (
    ("Temperatures", (("CPU", "cpu_temperature"), ("GPU", "gpu_temperature"))),
    ("Memory", (("RAM", "ram"), ("VRAM", "vram"))),
    ("Utilization", (("CPU", "cpu_utilization"), ("GPU", "gpu_utilization"))),
    ("Power", (("CPU", "cpu_power_watts"), ("GPU", "gpu_power_watts"))),
)


def describe_monitor(monitor):
    geometry = monitor.get_geometry()
    connector = monitor.get_connector() or "Unnamed display"
    description = monitor.get_description()
    label = f" ({description})" if description and description != connector else ""
    return (f"{connector}{label} · {geometry.width}×{geometry.height}"
            f" @ {monitor.get_scale():g}×")


def find_monitor(display, selection):
    if selection is None:
        return None
    for index, monitor in enumerate(display.get_monitors(), start=1):
        if selection in (str(index), monitor.get_connector()):
            return monitor
    raise ValueError(f"Monitor {selection!r} is unavailable.")


def color(value):
    rgba = Gdk.RGBA()
    rgba.parse(value)
    return rgba


def mix_color(background, foreground, fraction):
    blended = Gdk.RGBA()
    for channel in ("red", "green", "blue"):
        start = getattr(background, channel)
        end = getattr(foreground, channel)
        setattr(blended, channel, start + (end - start) * fraction)
    blended.alpha = 1
    return blended


class Palette:
    def __init__(self, theme):
        background = color(theme.background)
        self.foreground = color(theme.foreground)
        self.values = color(theme.values)
        self.titles = color(theme.titles)
        self.card = mix_color(background, self.foreground, 0.05)
        self.border = mix_color(background, self.foreground, 0.17)
        self.gauge = mix_color(background, self.foreground, 0.19)


DEFAULT_PALETTE = Palette(Theme())


def draw_text(snapshot, context, text, x, y, size, max_width, foreground, weight):
    layout = Pango.Layout.new(context)
    font = Pango.FontDescription()
    font.set_family("Sans")
    font.set_weight(weight)
    font.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(text, -1)
    layout.set_single_paragraph_mode(True)
    text_width, _ = layout.get_pixel_size()
    if text_width > max_width:
        font.set_absolute_size(size * max_width / text_width * Pango.SCALE)
        layout.set_font_description(font)
    snapshot.save()
    position = Graphene.Point()
    position.init(x, y)
    snapshot.translate(position)
    snapshot.append_layout(layout, foreground)
    snapshot.restore()


def draw_rect(snapshot, x, y, width, height, radius, fill, border=None):
    bounds = Graphene.Rect()
    bounds.init(x, y, width, height)
    outline = Gsk.RoundedRect()
    outline.init_from_rect(bounds, min(radius, width / 2, height / 2))
    snapshot.push_rounded_clip(outline)
    snapshot.append_color(fill, bounds)
    snapshot.pop()
    if border is not None:
        snapshot.append_border(outline, [1.0] * 4, [border] * 4)


def metric(field, value):
    """Return the main value, optional detail, and optional gauge fill."""
    if value is None:
        return "—", "Unavailable", None
    if field.endswith("temperature"):
        return f"{value:.0f}°C", None, None
    if field.endswith("_utilization"):
        return f"{value:.0%}", None, value
    if field.endswith("_power_watts"):
        return f"{value:.1f} W", None, None
    return f"{value.used / 1024**3:.1f}", f"of {value.total / 1024**3:.1f} GiB", value.fraction


def draw_metrics(snapshot, context, width, height, page, sample, palette=DEFAULT_PALETTE):
    title, fields = page
    if min(width, height) < 32:
        return
    scale = min(width, height) / 360
    margin = 22 * scale
    gap = 12 * scale
    draw_text(snapshot, context, title, margin, margin, 23 * scale, width - 2 * margin,
              palette.titles, Pango.Weight.SEMIBOLD)

    stacked = len(fields) == 2 and width < 1.3 * height
    columns = 1 if stacked else len(fields)
    rows = len(fields) if stacked else 1
    top = margin + 42 * scale
    card_width = (width - 2 * margin - (columns - 1) * gap) / columns
    card_height = (height - top - margin - (rows - 1) * gap) / rows
    padding = 19 * scale
    for index, (label, field) in enumerate(fields):
        x = margin + (index % columns) * (card_width + gap)
        y = top + (index // columns) * (card_height + gap)
        draw_rect(snapshot, x, y, card_width, card_height, 13 * scale, palette.card, palette.border)

        text_x = x + padding
        text_width = card_width - 2 * padding
        value, detail, fill = metric(field, getattr(sample, field))
        value_size = min(86 * scale, card_height * 0.39)
        draw_text(snapshot, context, label, text_x, y + padding, 17 * scale, text_width,
                  palette.foreground, Pango.Weight.SEMIBOLD)
        draw_text(snapshot, context, value, text_x, y + card_height * 0.24, value_size,
                  text_width, palette.values, Pango.Weight.BOLD)
        if detail:
            draw_text(snapshot, context, detail, text_x, y + card_height * 0.73, 16 * scale,
                      text_width, palette.foreground, Pango.Weight.NORMAL)
        if fill is not None:
            gauge_y = y + card_height - 12 * scale
            draw_rect(snapshot, text_x, gauge_y, text_width, 4 * scale, 2 * scale, palette.gauge)
            if fill > 0:
                draw_rect(snapshot, text_x, gauge_y, text_width * min(fill, 1),
                          4 * scale, 2 * scale, palette.values)


class MetricPage(Gtk.Widget):
    def __init__(self, page, palette):
        super().__init__()
        self.page = page
        self.palette = palette
        self.sample = Sample()

    def update(self, sample):
        self.sample = sample
        self.queue_draw()

    def do_snapshot(self, snapshot):
        draw_metrics(snapshot, self.get_pango_context(), self.get_width(), self.get_height(),
                     self.page, self.sample, self.palette)


class Dashboard(Gtk.ApplicationWindow):
    def __init__(self, app, display, target, preferences, paths, *, windowed=False,
                 skip_taskbar=False):
        super().__init__(application=app, title="Perf Monitor Screen")
        self.interval = preferences.interval
        self.add_css_class("monitor-dashboard")
        self.set_default_size(840, 360)
        self.monitor = HardwareMonitor(preferences.gpu)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hardware")
        self.pending = self.executor.submit(self.monitor.sample)
        self.sample = Sample()
        self.index = 0
        self.paused = False
        self.rotation_timer = 0
        self.idle_cookie = 0

        self.css = Gtk.CssProvider()
        self.css.load_from_data((
            ".monitor-dashboard, .monitor-dashboard stack, .monitor-dashboard picture "
            f"{{ background-color: {preferences.theme.background}; }}"
        ).encode())
        Gtk.StyleContext.add_provider_for_display(display, self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.stack = Gtk.Stack(transition_duration=280)
        self.set_child(self.stack)
        self.pages = []
        palette = Palette(preferences.theme)
        for definition in PAGES:
            page = MetricPage(definition, palette)
            self.stack.add_child(page)
            self.pages.append((page, None))
        for path in paths:
            picture = Gtk.Picture(can_shrink=True)
            picture.set_content_fit(Gtk.ContentFit.COVER if preferences.slide_fit == "cover"
                                    else Gtk.ContentFit.CONTAIN)
            self.stack.add_child(picture)
            self.pages.append((picture, path))

        self.stack.set_visible_child(self.pages[0][0])
        self.stack.connect("notify::transition-running", self.release_slides)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        self.add_controller(keys)
        self.connect("close-request", self.close_dashboard)
        if skip_taskbar:
            # Load the X11 surface methods and set the hint before mapping the window.
            from gi.repository import GdkX11
            self.realize()
            GdkX11.X11Surface.set_skip_taskbar_hint(self.get_surface(), True)
        if not windowed:
            self.set_cursor_from_name("none")
            if target is None:
                self.fullscreen()
            else:
                self.fullscreen_on_monitor(target)
        self.present()
        if not windowed:
            self.idle_cookie = app.inhibit(self, Gtk.ApplicationInhibitFlags.IDLE,
                                           "Keep the cooler display visible")
        self.sample_timer = GLib.timeout_add(1000, self.refresh_sample)
        self.restart_rotation()

    def refresh_sample(self):
        if self.pending.done():
            try:
                self.sample = self.pending.result()
            except OSError as error:
                self.sample = Sample()
                print(f"Could not read hardware data: {error}", file=sys.stderr)
            self.pending = self.executor.submit(self.monitor.sample)
            visible = self.stack.get_visible_child()
            if isinstance(visible, MetricPage):
                visible.update(self.sample)
        return GLib.SOURCE_CONTINUE

    def load_slide(self, picture, path):
        if picture.get_paintable() is not None:
            return True
        try:
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert("RGBA")
                width, height = image.size
                texture = Gdk.MemoryTexture.new(
                    width, height, Gdk.MemoryFormat.R8G8B8A8,
                    GLib.Bytes.new(image.tobytes()), width * 4,
                )
                picture.set_paintable(texture)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            print(f"Skipping slide {path}: {error}", file=sys.stderr)
            return False
        return True

    def release_slides(self, *_args):
        if self.stack.get_transition_running():
            return
        visible = self.stack.get_visible_child()
        for picture, path in self.pages:
            if path is not None and picture is not visible:
                picture.set_paintable(None)

    def advance(self, direction):
        while True:
            candidate = (self.index + direction) % len(self.pages)
            page, path = self.pages[candidate]
            if path is None or self.load_slide(page, path):
                break
            self.pages.pop(candidate)
            self.stack.remove(page)
            if candidate < self.index:
                self.index -= 1
        self.index = candidate
        transition = Gtk.StackTransitionType.SLIDE_LEFT if direction > 0 else Gtk.StackTransitionType.SLIDE_RIGHT
        self.stack.set_transition_type(transition)
        self.stack.set_visible_child(page)
        if isinstance(page, MetricPage):
            page.update(self.sample)
        self.release_slides()

    def restart_rotation(self):
        if self.rotation_timer:
            GLib.source_remove(self.rotation_timer)
            self.rotation_timer = 0
        if not self.paused:
            self.rotation_timer = GLib.timeout_add(round(self.interval * 1000), self.rotate)

    def rotate(self):
        self.advance(1)
        return GLib.SOURCE_CONTINUE

    def key_pressed(self, _controller, key, _keycode, _state):
        if key in (Gdk.KEY_Escape, Gdk.KEY_q, Gdk.KEY_Q):
            self.close()
        elif key == Gdk.KEY_space:
            self.paused = not self.paused
            self.restart_rotation()
        elif key in (Gdk.KEY_Left, Gdk.KEY_Right):
            self.advance(1 if key == Gdk.KEY_Right else -1)
            self.restart_rotation()
        else:
            return False
        return True

    def close_dashboard(self, _window):
        Gtk.StyleContext.remove_provider_for_display(self.get_display(), self.css)
        if self.rotation_timer:
            GLib.source_remove(self.rotation_timer)
        GLib.source_remove(self.sample_timer)
        if self.idle_cookie:
            self.get_application().uninhibit(self.idle_cookie)
        self.executor.shutdown(wait=False, cancel_futures=True)
        return False

