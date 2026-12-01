"""Read Linux hardware statistics without requiring elevated privileges."""

import csv
import math
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Memory:
    used: int
    total: int

    @property
    def fraction(self):
        return self.used / self.total


@dataclass(frozen=True)
class Gpu:
    address: str
    temperature: float | None
    vram: Memory | None
    utilization: float | None
    power_watts: float | None = None


@dataclass(frozen=True)
class Sample:
    cpu_temperature: float | None = None
    gpu_temperature: float | None = None
    ram: Memory | None = None
    vram: Memory | None = None
    cpu_utilization: float | None = None
    gpu_utilization: float | None = None
    cpu_power_watts: float | None = None
    gpu_power_watts: float | None = None


def read_text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def integer(value):
    try:
        return int(value)
    except ValueError:
        return None


def percent_fraction(percent):
    if percent is not None and 0 <= percent <= 100:
        return percent / 100
    return None


def memory(used, total):
    if used is not None and used >= 0 and total is not None and total > 0:
        return Memory(used, total)
    return None


def pci_address(value):
    match = re.fullmatch(r"([0-9a-f]{4,8}):([0-9a-f]{2}:[0-9a-f]{2}\.[0-7])", value.lower())
    if match:
        return f"{int(match[1], 16):04x}:{match[2]}"
    return None


def cpu_counters(stat):
    fields = stat.splitlines()[0].split() if stat else []
    if len(fields) < 5 or fields[0] != "cpu":
        return None
    try:
        counters = [int(value) for value in fields[1:9]]
    except ValueError:
        return None
    # Guest time is already included in user and nice time.
    return sum(counters), sum(counters[3:5])


def cpu_usage(previous, current):
    if previous is None or current is None:
        return None
    total = current[0] - previous[0]
    idle = current[1] - previous[1]
    if total <= 0:
        return None
    return min(1.0, max(0.0, (total - idle) / total))


class CpuPackagePower:
    def __init__(self, sys_root):
        powercap = sys_root / "class/powercap"
        self.zones = []
        # The MSR and MMIO interfaces can expose the same physical packages.
        for driver in ("intel-rapl", "intel-rapl-mmio"):
            self.zones = [
                zone for zone in sorted(powercap.glob(f"{driver}:*"))
                if re.fullmatch(r"package-\d+", read_text(zone / "name"))
            ]
            if self.zones:
                break
        self.previous = None

    def sample(self):
        energies = [integer(read_text(zone / "energy_uj")) for zone in self.zones]
        if not energies or any(value is None or value < 0 for value in energies):
            self.previous = None
            return None
        now = time.monotonic()
        previous = self.previous
        self.previous = now, energies
        if previous is None or now <= previous[0]:
            return None
        total_uj = 0
        for zone, before, after in zip(self.zones, previous[1], energies):
            delta = after - before
            if delta < 0:
                maximum = integer(read_text(zone / "max_energy_range_uj"))
                if maximum is None or maximum < before:
                    return None
                delta += maximum
            total_uj += delta
        return total_uj / 1_000_000 / (now - previous[0])


def system_ram(meminfo):
    values = {}
    for line in meminfo.splitlines():
        name, _, value = line.partition(":")
        fields = value.split()
        if fields:
            values[name] = integer(fields[0])
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if total is not None and available is not None:
        return memory((total - available) * 1024, total * 1024)
    return None


CPU_LABELS = {
    "k10temp": ("tdie", "tctl"),
    "zenpower": ("tdie", "tctl"),
    "coretemp": ("package id", "physical id", "core"),
    "k8temp": ("core",),
    "cpu_thermal": ("cpu",),
    "x86_pkg_temp": ("package",),
}


def temperature_inputs(hwmon):
    for path in sorted(hwmon.glob("temp*_input")):
        label = read_text(path.with_name(path.name.replace("_input", "_label"))).lower()
        milli_celsius = integer(read_text(path))
        if milli_celsius is not None:
            yield label, milli_celsius / 1000


def cpu_temperature(sys_root):
    temperatures = []
    for device in (sys_root / "class/hwmon").glob("hwmon*"):
        labels = CPU_LABELS.get(read_text(device / "name"))
        if not labels:
            continue
        readings = list(temperature_inputs(device))
        for preferred in labels:
            matches = [value for label, value in readings if label.startswith(preferred)]
            if matches:
                temperatures.append(max(matches))
                break
        else:
            if len(readings) == 1:
                temperatures.append(readings[0][1])
    if temperatures:
        return max(temperatures)

    for zone in sorted((sys_root / "class/thermal").glob("thermal_zone*")):
        kind = read_text(zone / "type").lower()
        if kind in {"x86_pkg_temp", "cpu-thermal", "cpu_thermal", "cpu"}:
            value = integer(read_text(zone / "temp"))
            if value is not None:
                temperatures.append(value / 1000)
    return max(temperatures, default=None)


def gpus_from_nvidia(output):
    for row in csv.reader(output.splitlines(), skipinitialspace=True):
        if len(row) != 6:
            continue
        address = pci_address(row[0].strip())
        if address is None:
            continue
        temperature, used, total, busy = (integer(value.strip()) for value in row[1:5])
        try:
            watts = float(row[5])
        except ValueError:
            watts = None
        if watts is not None and (not math.isfinite(watts) or watts < 0):
            watts = None
        utilization = percent_fraction(busy)
        vram = memory(used, total)
        if vram is not None:
            vram = Memory(vram.used * 1024**2, vram.total * 1024**2)
        if any(value is not None for value in (temperature, vram, utilization, watts)):
            yield Gpu(address, temperature, vram, utilization, watts)


def nvidia_gpus(command):
    if command is None:
        return []
    try:
        result = subprocess.run(
            [command, "--query-gpu=pci.bus_id,temperature.gpu,memory.used,memory.total,utilization.gpu,power.draw",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=0.8, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return list(gpus_from_nvidia(result.stdout))


def amd_gpu(device):
    utilization = percent_fraction(integer(read_text(device / "gpu_busy_percent")))
    vram = memory(
        integer(read_text(device / "mem_info_vram_used")),
        integer(read_text(device / "mem_info_vram_total")),
    )
    readings = []
    watts = None
    for hwmon in (device / "hwmon").glob("hwmon*"):
        if read_text(hwmon / "name") != "amdgpu":
            continue
        readings.extend(temperature_inputs(hwmon))
        for channel in ("power1_average", "power1_input"):
            microwatts = integer(read_text(hwmon / channel))
            if microwatts is not None and microwatts >= 0:
                watts = microwatts / 1_000_000
                break
    preferred = dict(readings)
    temperature = preferred.get("edge", preferred.get("junction"))
    if temperature is None and readings:
        temperature = readings[0][1]
    if any(value is not None for value in (temperature, vram, utilization, watts)):
        return Gpu(device.resolve().name, temperature, vram, utilization, watts)
    return None


class HardwareMonitor:
    def __init__(self, gpu_address=None, proc_root=Path("/proc"), sys_root=Path("/sys")):
        self.proc_root = proc_root
        self.sys_root = sys_root
        self.previous_cpu = None
        self.cpu_power = CpuPackagePower(sys_root)
        self.gpu_address = gpu_address

        devices = [
            path / "device"
            for path in sorted((sys_root / "class/drm").glob("card*"))
            if re.fullmatch(r"card\d+", path.name)
        ]
        vendors = [(device, read_text(device / "vendor")) for device in devices]
        self.amd_devices = [device for device, vendor in vendors if vendor == "0x1002"]
        self.nvidia_command = None
        if not any(vendor for _, vendor in vendors) or any(v == "0x10de" for _, v in vendors):
            self.nvidia_command = shutil.which("nvidia-smi")

    def sample(self):
        current_cpu = cpu_counters(read_text(self.proc_root / "stat"))
        utilization = cpu_usage(self.previous_cpu, current_cpu)
        self.previous_cpu = current_cpu

        gpu = self.read_gpu()
        return Sample(
            cpu_temperature=cpu_temperature(self.sys_root),
            gpu_temperature=gpu.temperature if gpu else None,
            ram=system_ram(read_text(self.proc_root / "meminfo")),
            vram=gpu.vram if gpu else None,
            cpu_utilization=utilization,
            gpu_utilization=gpu.utilization if gpu else None,
            cpu_power_watts=self.cpu_power.sample(),
            gpu_power_watts=gpu.power_watts if gpu else None,
        )

    def read_gpu(self):
        amd_devices = self.amd_devices
        if self.gpu_address is not None:
            amd_devices = [device for device in amd_devices if device.resolve().name == self.gpu_address]
            if amd_devices:
                return amd_gpu(amd_devices[0])
            return next(
                (gpu for gpu in nvidia_gpus(self.nvidia_command) if gpu.address == self.gpu_address),
                None,
            )

        candidates = nvidia_gpus(self.nvidia_command)
        if not candidates:
            candidates = [gpu for device in amd_devices if (gpu := amd_gpu(device))]
            candidates.sort(key=lambda gpu: gpu.vram.total if gpu.vram else 0, reverse=True)
        if candidates:
            self.gpu_address = candidates[0].address
            return candidates[0]
        return None
