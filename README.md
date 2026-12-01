# Perf Monitor Screen

A vibe coded Linux desktop dashboard for a small cooler display that appears as a separate
monitor in your desktop settings. It scrolls through CPU and GPU temperatures,
RAM and VRAM usage, CPU and GPU utilization, CPU and GPU power draw, and your own images.
Hardware readings update about once a second, independently of the page interval.

## Configure on Ubuntu

Install the GTK 4 and Pillow bindings if needed, then use the system Python from
a terminal in your graphical desktop session.

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 python3-pil
/usr/bin/python3 monitor_screen.py --configure
```

1. Select the cooler monitor and set the number of seconds per page.
2. Add images or folders, arrange their order, and choose how they fit the screen.
3. Pick colors for the background, foreground text, metric values, and page titles.
4. Choose **Preview** to check the current settings in a window, or **Launch fullscreen**
   to run the dashboard on the chosen monitor. Select **Save settings** to keep
   your choices for future launches.

Settings are stored in `~/.config/perf-monitor-screen/settings.json` by default
and follow `XDG_CONFIG_HOME` when it is set.

<img src="assets/configuration-gui.png" alt="Perf Monitor Screen configuration window" width="344">

## Launch automatically at login

Ubuntu starts the dashboard as the `perf-monitor-screen.service` user service
when you sign in to your graphical desktop and stops it at logout. It opens
fullscreen on the cooler monitor and stays out of the dock. The login dashboard
uses X11 or XWayland for the taskbar hint.

1. From the app directory, run `/usr/bin/python3 monitor_screen.py --configure`.
2. Select your cooler monitor. Under **Startup and hardware**, turn on
   **Launch fullscreen at login**, then select **Save settings**.
3. With the cooler monitor connected, sign out and sign back in. Verify that
   the dashboard opens fullscreen on the selected monitor, its pages rotate,
   and the Ubuntu dock has no running dashboard icon.

The app creates `~/.config/autostart/org.local.PerfMonitorScreen.desktop` by
default, or uses the `autostart` directory under `XDG_CONFIG_HOME` when set.
If you enabled startup with an older version or moved the app folder, open
Settings from the current location and select **Save settings** to update the
launcher. To disable startup, turn off **Launch fullscreen at login** and
select **Save settings**.

Inspect the service during a graphical session with
`systemctl --user status perf-monitor-screen.service`.

## Run from the command line

Start the dashboard with the saved settings, or pass options to override them
for a single run.

```sh
/usr/bin/python3 monitor_screen.py
/usr/bin/python3 monitor_screen.py --list-monitors
/usr/bin/python3 monitor_screen.py --daemon
```

Find the cooler display by connector or resolution and substitute its connector
for `DP-2` in the example. You can also use its number from the monitor list.

```sh
/usr/bin/python3 monitor_screen.py --monitor DP-2 --interval 6 --slides "$HOME/Pictures/Cooler"
```

Fullscreen is the default. `--windowed` opens a resizable preview.
`--daemon` runs the fullscreen dashboard in the same mode used at login. Use **Space**
to pause or resume the rotation, **← / →** to switch pages, and **Esc** or **Q**
to quit. The app requests that the desktop keep the display awake while it runs.

## Add your slides

Add PNG, JPEG, WebP, or TIFF images. Use the arrow buttons in Settings to reorder
individual files and folders. Images within a folder play alphabetically, so
names such as `01-welcome.png` and `02-photo.jpg` control their order. Relaunch
the dashboard after adding or removing files. Slides come after the four
hardware pages. On the command line, repeat `--slides` to replace the saved
list with one or more files or folders. Use `--no-slides` for a hardware-only run.

Use images that match the panel's aspect ratio for a full-screen fit. By default
the whole image stays visible, with bars as needed. Add `--slide-fit cover` to
fill the display and crop the edges.

## Hardware readings

The dashboard reads CPU utilization and RAM from Linux, CPU temperature from
kernel hardware sensors, and GPU temperature, VRAM, and utilization from the NVIDIA
`nvidia-smi` tool or AMD's `amdgpu` driver. It selects the first readable
NVIDIA GPU, falling back to the AMD GPU with the most reported VRAM. Use
`lspci -D` to find a specific GPU and pass its address with
`--gpu 0000:01:00.0`. Sensors the driver cannot expose show **Unavailable**.

The **Power** slide shows watts. CPU power is the combined draw of the CPU
packages, averaged between two samples from readable Linux RAPL energy counters.
If your user cannot read those counters, the CPU card shows **Unavailable**.
GPU power comes from the selected NVIDIA or AMD device. On AMD APUs the driver
can include CPU consumption in the GPU sensor reading. [AMDGPU sensor documentation](https://docs.kernel.org/gpu/amdgpu/thermal.html)

```sh
/usr/bin/python3 monitor_screen.py --print-stats
```

The JSON diagnostic works without a display. Memory values are in bytes,
temperatures in degrees Celsius, and CPU and GPU utilization are fractions from 0 to 1.
`cpu_power_watts` and `gpu_power_watts` are in watts. An unavailable reading is `null`.

To check the slide on your hardware, open a preview and press **→** three times
to reach **Power**. Each available sensor should update about once a second.

```sh
/usr/bin/python3 monitor_screen.py --windowed --no-slides
```

### Enable CPU power readings on Ubuntu

If the CPU card shows **Unavailable** because the RAPL counters require root,
run the following from a terminal as the desktop user who runs the dashboard.
The rule grants members of that user's primary group read access to the CPU
package energy counters. The shell fills in the numeric group ID automatically.

```sh
sudo tee /etc/udev/rules.d/99-perf-monitor-power.rules >/dev/null <<EOF
ACTION=="add", SUBSYSTEM=="powercap", KERNEL=="intel-rapl*:*", ATTR{name}=="package-[0-9]*", RUN+="/usr/bin/chgrp $(id -g) /sys%p/energy_uj", RUN+="/usr/bin/chmod 0440 /sys%p/energy_uj"
EOF

sudo udevadm control --reload-rules
sudo udevadm trigger --action=add --settle --subsystem-match=powercap --attr-match='name=package-[0-9]*'
```

This applies the permissions immediately and at subsequent boots. From the app
directory, run the diagnostic as your desktop user.

```sh
/usr/bin/python3 monitor_screen.py --print-stats
```

On supported hardware, `cpu_power_watts` should now contain a number. A running
dashboard picks up the reading within a few seconds.

## Development

`monitor_screen.py` handles startup and arguments, `settings_window.py` contains
the settings GUI, and `preferences.py` handles settings and login startup.
`dashboard.py` renders and rotates pages, and `hardware.py` samples Linux metrics.
Run the headless checks with `/usr/bin/python3 -m unittest discover -s tests`.
Tests live in `tests/` and screenshots live in `assets/`.
