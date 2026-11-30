import tempfile
import unittest
from pathlib import Path

from hardware import HardwareMonitor, Memory, cpu_counters, cpu_usage, gpus_from_nvidia


class HardwareTests(unittest.TestCase):
    def test_cpu_load_excludes_guest_double_counting_and_treats_io_wait_as_idle(self):
        before = cpu_counters("cpu 10 5 20 50 10 0 5 0 3 2")
        after = cpu_counters("cpu 30 5 35 100 20 0 10 0 10 2")
        self.assertEqual(cpu_usage(before, after), 0.4)
        self.assertIsNone(cpu_usage(after, after))

    def test_nvidia_dedicated_memory_and_unavailable_channels(self):
        cards = list(gpus_from_nvidia(
            "00000000:01:00.0, [N/A], 512, 16384, 68\n"
            "00000000:02:00.0, 37, [N/A], [N/A], [N/A]\n"
        ))
        self.assertEqual(cards[0].address, "0000:01:00.0")
        self.assertIsNone(cards[0].temperature)
        self.assertEqual(cards[0].vram, Memory(512 * 1024**2, 16 * 1024**3))
        self.assertEqual(cards[0].utilization, 0.68)
        self.assertEqual(cards[1].temperature, 37)
        self.assertIsNone(cards[1].vram)
        self.assertIsNone(cards[1].utilization)

    def test_linux_sample_keeps_cpu_and_gpu_metrics_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gpu = root / "sys/devices/0000:03:00.0"
            files = {
                root / "proc/meminfo": "MemTotal: 8192 kB\nMemAvailable: 2048 kB\n",
                root / "proc/stat": "cpu 10 0 0 90 0 0 0 0\n",
                root / "sys/class/hwmon/hwmon0/name": "k10temp\n",
                root / "sys/class/hwmon/hwmon0/temp1_label": "Tctl\n",
                root / "sys/class/hwmon/hwmon0/temp1_input": "65000\n",
                root / "sys/class/hwmon/hwmon0/temp2_label": "Tdie\n",
                root / "sys/class/hwmon/hwmon0/temp2_input": "52000\n",
                gpu / "vendor": "0x1002\n",
                gpu / "gpu_busy_percent": "0\n",
                gpu / "mem_info_vram_used": str(3 * 1024**3),
                gpu / "mem_info_vram_total": str(8 * 1024**3),
                gpu / "hwmon/hwmon1/name": "amdgpu\n",
                gpu / "hwmon/hwmon1/temp1_label": "edge\n",
                gpu / "hwmon/hwmon1/temp1_input": "44000\n",
            }
            for path, contents in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(contents)
            card = root / "sys/class/drm/card0"
            card.mkdir(parents=True)
            (card / "device").symlink_to(gpu, target_is_directory=True)

            monitor = HardwareMonitor("0000:03:00.0", root / "proc", root / "sys")
            first = monitor.sample()
            (root / "proc/stat").write_text("cpu 25 0 0 125 0 0 0 0\n")
            (gpu / "gpu_busy_percent").write_text("72\n")
            second = monitor.sample()
            (gpu / "gpu_busy_percent").unlink()
            third = monitor.sample()

        self.assertIsNone(first.cpu_utilization)
        self.assertEqual(first.gpu_utilization, 0.0)
        self.assertEqual(second.cpu_utilization, 0.3)
        self.assertEqual(second.gpu_utilization, 0.72)
        self.assertIsNone(third.gpu_utilization)
        self.assertEqual(third.vram, second.vram)
        self.assertEqual(second.cpu_temperature, 52)
        self.assertEqual(second.gpu_temperature, 44)
        self.assertEqual(second.ram, Memory(6144 * 1024, 8192 * 1024))
        self.assertEqual(second.vram, Memory(3 * 1024**3, 8 * 1024**3))
