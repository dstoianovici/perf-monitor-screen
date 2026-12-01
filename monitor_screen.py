"""Fullscreen Linux cooler-display dashboard."""

import argparse
import json
import sys
import time
from dataclasses import asdict, fields, replace
from pathlib import Path

from hardware import HardwareMonitor
from preferences import Preferences, SLIDE_FITS, load_preferences, slide_paths


def automatic(value):
    return None if value.lower() == "auto" else value


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--configure", action="store_true", help="open the graphical settings window")
    modes.add_argument("--list-monitors", action="store_true", help="list available displays and exit")
    modes.add_argument("--print-stats", action="store_true", help="print one JSON sample and exit")
    modes.add_argument("--daemon", action="store_true", help="run fullscreen without a taskbar icon")
    parser.add_argument("--windowed", action="store_true", help="preview in a resizable window")
    parser.add_argument("--monitor", type=automatic, default=argparse.SUPPRESS,
                        help="connector, 1-based display number, or auto")
    parser.add_argument("--interval", type=float, default=argparse.SUPPRESS,
                        help="seconds per page (default: 8)")
    slides = parser.add_mutually_exclusive_group()
    slides.add_argument("--slides", type=Path, action="append", default=argparse.SUPPRESS,
                        metavar="PATH", help="image or directory (repeatable, replaces saved sources)")
    slides.add_argument("--no-slides", dest="slides", action="store_const", const=(),
                        default=argparse.SUPPRESS, help="skip any saved slides")
    parser.add_argument("--slide-fit", choices=SLIDE_FITS, default=argparse.SUPPRESS,
                        help="fit the entire image or crop it to fill the screen")
    parser.add_argument("--gpu", type=automatic, default=argparse.SUPPRESS, metavar="PCI_ADDRESS",
                        help="PCI address of the GPU to monitor, or auto")
    options = parser.parse_args(argv)
    if options.daemon and options.windowed:
        parser.error("--daemon requires fullscreen")
    return parser, options


def main(argv=None):
    parser, options = arguments(argv)
    overrides = {field.name: getattr(options, field.name) for field in fields(Preferences)
                 if hasattr(options, field.name)}
    warning = ""
    if not options.list_monitors:
        try:
            saved = load_preferences()
        except (OSError, ValueError) as error:
            if not options.configure:
                parser.error(str(error))
            saved = Preferences()
            warning = f"{error} Saving will replace the unreadable settings."
        try:
            preferences = replace(saved, **overrides)
            if not (options.configure or options.print_stats):
                paths = slide_paths(preferences.slides)
        except (OSError, ValueError) as error:
            parser.error(str(error))

    if options.print_stats:
        hardware = HardwareMonitor(preferences.gpu)
        hardware.sample()
        time.sleep(1)
        print(json.dumps(asdict(hardware.sample()), indent=2))
        return 0

    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk
        if options.daemon:
            # Ubuntu Wayland sessions can use the XWayland taskbar hint.
            gi.require_version("GdkX11", "4.0")
            Gdk.set_allowed_backends("x11")
        from gi.repository import Gio, Gtk
        from dashboard import Dashboard, describe_monitor, find_monitor
        if options.configure:
            from settings_window import SettingsWindow
    except (ImportError, ValueError) as error:
        print(f"Missing desktop dependencies ({error}). See the README for installation.", file=sys.stderr)
        return 1

    Gtk.init_check()
    display = Gdk.Display.get_default()
    if display is None:
        message = ("Daemon mode requires an X11 or XWayland display." if options.daemon
                   else "No graphical display is available. Launch from your Linux desktop session.")
        print(message, file=sys.stderr)
        return 1

    if options.list_monitors:
        for index, monitor in enumerate(display.get_monitors(), start=1):
            print(f"{index}  {describe_monitor(monitor)}")
        return 0

    if options.configure:
        def open_window(application):
            SettingsWindow(application, display, preferences, warning)
    else:
        try:
            target = None if options.windowed else find_monitor(display, preferences.monitor)
        except ValueError as error:
            parser.error(f"{error} Run --list-monitors or --configure.")

        def open_window(application):
            Dashboard(application, display, target, preferences, paths,
                      windowed=options.windowed, skip_taskbar=options.daemon)

    app = Gtk.Application(
        application_id="org.local.PerfMonitorScreen", flags=Gio.ApplicationFlags.NON_UNIQUE
    )
    app.connect("activate", open_window)
    return app.run([])


if __name__ == "__main__":
    sys.exit(main())
