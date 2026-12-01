"""Dashboard settings and per-user login launch configuration."""

import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from hardware import pci_address


SLIDE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
SLIDE_FITS = ("contain", "cover")
MIN_INTERVAL = 0.5
MAX_INTERVAL = 86400
AUTOSTART_MARKER = "X-PerfMonitorScreen-Managed=true"


@dataclass(frozen=True)
class Theme:
    background: str = "#090C11"
    foreground: str = "#A8B8C7"
    values: str = "#57E6C4"
    titles: str = "#F0F5FA"

    def __post_init__(self):
        for name, value in asdict(self).items():
            if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                raise ValueError(f"The {name} color must be a hex color such as #57E6C4.")
            object.__setattr__(self, name, value.upper())


@dataclass(frozen=True)
class Preferences:
    monitor: str | None = None
    interval: float = 8
    slides: tuple[Path, ...] = ()
    slide_fit: str = "contain"
    gpu: str | None = None
    theme: Theme = Theme()

    def __post_init__(self):
        if self.monitor is not None and (not isinstance(self.monitor, str) or not self.monitor):
            raise ValueError("Choose a monitor connector or leave monitor selection automatic.")
        if type(self.interval) not in (float, int) or not MIN_INTERVAL <= self.interval <= MAX_INTERVAL:
            raise ValueError("Rotation interval must be between 0.5 and 86400 seconds.")
        if self.slide_fit not in SLIDE_FITS:
            raise ValueError("Slide fit must be 'contain' or 'cover'.")
        if not isinstance(self.slides, (list, tuple)):
            raise ValueError("Slides must be a list of image or folder paths.")
        if any(not isinstance(path, (str, Path)) or not str(path) for path in self.slides):
            raise ValueError("Each slide source must be an image or folder path.")
        object.__setattr__(self, "slides", tuple(Path(path) for path in self.slides))

        if self.gpu is not None:
            address = pci_address(self.gpu) if isinstance(self.gpu, str) else None
            if address is None:
                raise ValueError("Enter a GPU PCI address such as 0000:01:00.0 or leave it blank.")
            object.__setattr__(self, "gpu", address)
        if isinstance(self.theme, dict):
            object.__setattr__(self, "theme", Theme(**self.theme))
        if not isinstance(self.theme, Theme):
            raise ValueError("Theme colors must be an object.")


def config_directory():
    root = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    return root if root.is_absolute() else Path.home() / ".config"


def settings_path():
    return config_directory() / "perf-monitor-screen/settings.json"


def autostart_path():
    return config_directory() / "autostart/org.local.PerfMonitorScreen.desktop"


def load_preferences():
    path = settings_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Preferences()
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        return Preferences(**data)
    except (TypeError, ValueError) as error:
        raise ValueError(f"Could not load {path}: {error}") from error


def write_atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_preferences(preferences):
    data = asdict(preferences)
    data["slides"] = [str(path.expanduser().absolute()) for path in preferences.slides]
    write_atomic(settings_path(), json.dumps(data, indent=2) + "\n")


def slide_paths(inputs):
    paths = []
    for path in inputs:
        path = path.expanduser()
        if path.is_dir():
            paths.extend(
                sorted(
                    (file for file in path.iterdir()
                     if file.is_file() and file.suffix.lower() in SLIDE_EXTENSIONS),
                    key=lambda file: (file.name.casefold(), file.name),
                )
            )
        elif path.is_file() and path.suffix.lower() in SLIDE_EXTENSIONS:
            paths.append(path)
        else:
            raise ValueError(f"Expected an image or slide directory: {path}")
    return paths


def read_autostart_entry():
    try:
        return autostart_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def autostart_enabled():
    entry = read_autostart_entry()
    return entry is not None and AUTOSTART_MARKER in entry.splitlines()


def desktop_exec_argument(argument):
    # The desktop-entry string escapes are applied before Exec argument quoting.
    reserved = ('"', "$", "`", "\\")
    quoted = "".join("\\" + char if char in reserved else char for char in argument)
    value = '"' + quoted.replace("%", "%%") + '"'
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def set_autostart(enabled):
    path = autostart_path()
    entry = read_autostart_entry()
    if entry is not None and AUTOSTART_MARKER not in entry.splitlines():
        if enabled:
            raise ValueError(f"A startup entry already exists at {path}.")
        return
    if enabled:
        script = Path(__file__).with_name("monitor_screen.py").resolve()
        arguments = (
            "/usr/bin/systemd-run",
            "--user",
            "--unit=perf-monitor-screen.service",
            "--description=Perf Monitor Screen",
            "--property=PartOf=graphical-session.target",
            "--service-type=exec",
            "--collect",
            "--expand-environment=no",
            sys.executable,
            str(script),
            "--daemon",
        )
        command = " ".join(desktop_exec_argument(arg) for arg in arguments)
        write_atomic(
            path,
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Perf Monitor Screen\n"
            f"Exec={command}\n"
            "Terminal=false\n"
            "StartupNotify=false\n"
            f"{AUTOSTART_MARKER}\n",
        )
    elif entry is not None:
        path.unlink(missing_ok=True)
