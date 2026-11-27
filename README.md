# net-monitor

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A tiny, dependency-free **live network usage monitor** for Linux (and Windows),
plus a Wayland-native **desktop overlay** that pins its output to the KDE Plasma
desktop background — like conky, but built for Wayland.

![net-monitor desktop overlay](screenshot.png)

## Contents

| File | What it is |
|------|------------|
| `net_monitor.cpp` | The monitor. Reads interface byte counters (`/proc/net/dev` on Linux, IP Helper API on Windows) and prints live Down/Up rates + session totals. No external libraries. |
| `net_monitor_desktop.py` | A transparent, click-through overlay glued to the Wayland **background** layer (via `gtk-layer-shell`). Runs `net_monitor` and reflects its latest line. Can't be selected, moved or focused. |

## Build the monitor

```bash
g++ -std=c++17 -O2 net_monitor.cpp -o net_monitor
```

Windows (MinGW):

```bash
g++ -std=c++17 -O2 net_monitor.cpp -o net_monitor.exe -liphlpapi
```

## Use the monitor

```bash
./net_monitor            # sum of all real interfaces
./net_monitor eth0       # one interface only
./net_monitor --list     # list interfaces and their counters
```

Output updates once per second:

```
  Down:    1.27 KB/s (   0.01 Mbps)   Up:    4.65 KB/s (   0.04 Mbps)   |  Session: ↓ 1.27 KB  ↑ 4.65 KB
```

## Desktop overlay (KDE Plasma / Wayland)

Pins the live output to the desktop background, below all windows,
non-interactive (no select, no move), with click-through so desktop clicks
pass straight through.

### Dependencies (Debian/Ubuntu)

```bash
sudo apt-get install -y python3-gi python3-gi-cairo \
    gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 libgtk-layer-shell0
```

### Run

```bash
python3 net_monitor_desktop.py
```

(It launches the `net_monitor` binary sitting next to it, so build that first.)

### Autostart on login

Create `~/.config/autostart/net_monitor_desktop.desktop`:

```ini
[Desktop Entry]
Type=Application
Name=Net Monitor Desktop
Exec=/usr/bin/python3 /path/to/net-monitor/net_monitor_desktop.py
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
```

### Customize

Set environment variables before launch:

| Variable | Default | Meaning |
|----------|---------|---------|
| `NETMON_ANCHOR` | `top-right` | `top-left` / `top-right` / `bottom-left` / `bottom-right` |
| `NETMON_MARGIN_X` | `24` | horizontal margin (px) |
| `NETMON_MARGIN_Y` | `48` | vertical margin (px) |
| `NETMON_FONT_PT` | `12` | font size (points) |

## Notes

- The overlay needs a Wayland compositor that supports the layer-shell protocol
  (KWin on Plasma 6, wlroots-based compositors, etc.).
- If `python3-gi-cairo` is missing, the overlay still runs but click-through is
  disabled (the box area absorbs clicks instead of passing them through).

## License

[MIT](LICENSE) © 2026 vahshi1988
