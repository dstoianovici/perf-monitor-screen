import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace

import gi
from PIL import Image

from dashboard import Dashboard, PAGES, draw_metrics, metric
from hardware import Memory, Sample
from preferences import slide_paths

gi.require_version("PangoCairo", "1.0")
from gi.repository import Gtk, PangoCairo


class DashboardTests(unittest.TestCase):
    def test_power_page_shows_watts_and_handles_missing_sensors_independently(self):
        sample = Sample(gpu_power_watts=0.0)
        self.assertEqual(
            [(label, metric(field, getattr(sample, field))) for label, field in dict(PAGES)["Power"]],
            [("CPU", ("—", "Unavailable", None)), ("GPU", ("0.0 W", None, None))],
        )

    def test_metric_pages_fit_cooler_screen_aspect_ratios(self):
        fonts = PangoCairo.FontMap.get_default().create_context()
        sample = Sample(49, 57, Memory(4 * 1024**3, 16 * 1024**3), None, 0.41, 0.72, 65.3, 210.7)
        for width, height in [(1280, 480), (480, 480), (480, 800)]:
            for page in PAGES:
                with self.subTest(size=(width, height), page=page[0]):
                    snapshot = Gtk.Snapshot.new()
                    draw_metrics(snapshot, fonts, width, height, page, sample)
                    node = snapshot.to_node()
                    self.assertIsNotNone(node)
                    bounds = node.get_bounds()
                    self.assertGreaterEqual(bounds.get_x(), 0)
                    self.assertGreaterEqual(bounds.get_y(), 0)
                    self.assertGreater(bounds.get_width(), 0.85 * width)
                    self.assertLessEqual(bounds.get_x() + bounds.get_width(), width)
                    self.assertLessEqual(bounds.get_y() + bounds.get_height(), height)

    def test_slide_directory_order_and_high_definition_image(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            first = folder / "01-photo.PNG"
            second = folder / "02-art.png"
            Image.new("RGB", (3840, 2160), "#33aa88").save(first)
            second.touch()
            (folder / "notes.txt").touch()
            self.assertEqual(slide_paths([folder, first]), [first, second, first])

            picture = SimpleNamespace(paintable=None)
            picture.get_paintable = lambda: picture.paintable
            picture.set_paintable = lambda paintable: setattr(picture, "paintable", paintable)
            self.assertTrue(Dashboard.load_slide(None, picture, first))
            self.assertEqual(picture.paintable.get_width(), 3840)
            self.assertEqual(picture.paintable.get_height(), 2160)

    def test_corrupt_slide_is_skipped_when_rotating_backwards(self):
        with tempfile.TemporaryDirectory() as directory:
            bad_slide = Path(directory) / "broken.png"
            bad_slide.write_bytes(b"invalid image")
            picture = SimpleNamespace(get_paintable=lambda: None)
            first_page, last_page = object(), object()
            shown = []
            removed = []
            stack = SimpleNamespace(
                remove=removed.append,
                set_transition_type=lambda _transition: None,
                set_visible_child=shown.append,
            )
            window = SimpleNamespace(
                index=0,
                pages=[(first_page, None), (last_page, None), (picture, bad_slide)],
                stack=stack,
                load_slide=lambda page, path: Dashboard.load_slide(None, page, path),
                release_slides=lambda: None,
            )
            with redirect_stderr(io.StringIO()):
                Dashboard.advance(window, -1)
            self.assertEqual(shown, [last_page])
            self.assertEqual(removed, [picture])
            self.assertEqual(window.index, 1)
