import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hardware import Sample
from monitor_screen import arguments, main
from preferences import (
    Preferences,
    Theme,
    autostart_enabled,
    autostart_path,
    load_preferences,
    save_preferences,
    set_autostart,
    settings_path,
)


class PreferencesTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", {"XDG_CONFIG_HOME": directory}))

    def test_settings_round_trip_preserves_slide_order_and_colors(self):
        self.assertEqual(load_preferences(), Preferences())
        slides = (Path("/tmp/cover image.png"), Path("/tmp/second-folder"))
        theme = Theme("#162030", "#C1CDD5", "#25BD88", "#FFEEA9")
        preferences = Preferences("HDMI-A-1", 6.25, slides, "cover", "0000:01:00.0", theme)
        save_preferences(preferences)
        self.assertEqual(load_preferences(), preferences)

    def test_settings_without_theme_get_default_colors(self):
        settings_path().parent.mkdir()
        settings_path().write_text('{"interval": 7}')
        self.assertEqual(load_preferences(), Preferences(interval=7))

    def test_invalid_colors_are_rejected(self):
        with self.assertRaises(ValueError):
            Theme(background="invalid")

    def test_cli_uses_saved_gpu_unless_overridden(self):
        save_preferences(Preferences(gpu="0000:02:00.0"))
        with (
            patch("monitor_screen.HardwareMonitor") as monitor,
            patch("monitor_screen.time.sleep"),
            redirect_stdout(io.StringIO()),
        ):
            monitor.return_value.sample.return_value = Sample()
            self.assertEqual(main(["--print-stats"]), 0)
            monitor.assert_called_with("0000:02:00.0")
            self.assertEqual(main(["--print-stats", "--gpu", "auto"]), 0)
            monitor.assert_called_with(None)

    def test_login_setting_adds_and_removes_the_dashboard_launcher(self):
        self.assertFalse(autostart_enabled())
        set_autostart(True)
        self.assertTrue(autostart_enabled())
        entry = autostart_path().read_text()
        self.assertIn("Type=Application", entry)
        self.assertIn('"/usr/bin/systemd-run" "--user" "--unit=perf-monitor-screen.service"', entry)
        self.assertIn("--property=PartOf=graphical-session.target", entry)
        self.assertIn("monitor_screen.py", entry)
        self.assertIn('"--daemon"', entry)
        self.assertIn("StartupNotify=false", entry)
        set_autostart(False)
        self.assertFalse(autostart_enabled())
        self.assertFalse(autostart_path().exists())
        set_autostart(False)

    def test_existing_login_entry_is_upgraded_when_saved(self):
        launcher = autostart_path()
        launcher.parent.mkdir()
        launcher.write_text(
            "[Desktop Entry]\nType=Application\nExec=monitor_screen.py\n"
            "X-PerfMonitorScreen-Managed=true\n"
        )
        self.assertTrue(autostart_enabled())
        set_autostart(True)
        self.assertIn("--unit=perf-monitor-screen.service", launcher.read_text())

    def test_daemon_requires_fullscreen_dashboard(self):
        self.assertTrue(arguments(["--daemon"])[1].daemon)
        for option in ("--windowed", "--configure", "--list-monitors", "--print-stats"):
            with self.subTest(option=option), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                arguments(["--daemon", option])

    def test_login_entry_is_never_overwritten_if_externally_managed(self):
        launcher = autostart_path()
        launcher.parent.mkdir()
        entry = "[Desktop Entry]\nType=Application\nName=Manual launcher\nExec=manual\n"
        launcher.write_text(entry)
        with self.assertRaises(ValueError):
            set_autostart(True)
        set_autostart(False)
        self.assertEqual(launcher.read_text(), entry)
