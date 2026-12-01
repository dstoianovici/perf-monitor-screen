# Perf Monitor Screen

A vibe coded Linux desktop dashboard for a small cooler display that appears as a separate
monitor in your desktop settings. It scrolls through CPU and GPU temperatures,
RAM and VRAM usage, CPU and GPU utilization on one page, and your own images.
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

The dashboard starts when you sign in to your Ubuntu graphical desktop.

1. From the app directory, run `/usr/bin/python3 monitor_screen.py --configure`.
2. Select your cooler monitor. Under **Startup and hardware**, turn on
   **Launch fullscreen at login**, then select **Save settings**.
3. With the cooler monitor connected, sign out and sign back in. The dashboard
   should open fullscreen on the selected monitor using your saved settings.

The app creates `~/.config/autostart/org.local.PerfMonitorScreen.desktop` by
default, or uses the `autostart` directory under `XDG_CONFIG_HOME` when set.
If you move the app folder, open Settings from the new location and save again
to update the launcher. To disable startup, turn off **Launch fullscreen at
login** and select **Save settings**.

## Run from the command line

Start the dashboard with the saved settings, or pass options to override them
for a single run.

```sh
/usr/bin/python3 monitor_screen.py
/usr/bin/python3 monitor_screen.py --list-monitors
```

Find the cooler display by connector or resolution and substitute its connector
for `DP-2` in the example. You can also use its number from the monitor list.

```sh
/usr/bin/python3 monitor_screen.py --monitor DP-2 --interval 6 --slides "$HOME/Pictures/Cooler"
```

Fullscreen is the default. `--windowed` opens a resizable preview. Use **Space**
to pause or resume the rotation, **← / →** to switch pages, and **Esc** or **Q**
to quit. The app requests that the desktop keep the display awake while it runs.

## Add your slides

Add PNG, JPEG, WebP, or TIFF images. Use the arrow buttons in Settings to reorder
individual files and folders. Images within a folder play alphabetically, so
names such as `01-welcome.png` and `02-photo.jpg` control their order. Relaunch
the dashboard after adding or removing files. Slides come after the three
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

```sh
/usr/bin/python3 monitor_screen.py --print-stats
```

The JSON diagnostic works without a display. Memory values are in bytes,
temperatures in degrees Celsius, and CPU and GPU utilization are fractions from 0 to 1.

## Development

`monitor_screen.py` handles startup and arguments, `settings_window.py` contains
the settings GUI, and `preferences.py` handles settings and login startup.
`dashboard.py` renders and rotates pages, and `hardware.py` samples Linux metrics.
Run the headless checks with `/usr/bin/python3 -m unittest discover -s tests`.
