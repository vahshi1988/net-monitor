#!/usr/bin/env python3
"""
net_monitor_desktop — pin net_monitor's live output to the KDE Wayland desktop.

A transparent, click-through window glued to the Wayland *background* layer via
gtk-layer-shell. It cannot be selected, moved, focused or configured by the
user: the input region is empty (pointer events pass straight through to the
desktop) and it sits below every normal window.

It runs ./net_monitor as a child process and reflects its latest status line.
"""

import os
import re
import sys
import signal
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, Gdk, GtkLayerShell, GLib  # noqa: E402
import cairo  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
MONITOR = os.path.join(HERE, "net_monitor")

# --- positioning / look (override with env vars if you like) -----------------
ANCHOR = os.environ.get("NETMON_ANCHOR", "top-right")   # top-left/top-right/bottom-left/bottom-right
MARGIN_X = int(os.environ.get("NETMON_MARGIN_X", "24"))
MARGIN_Y = int(os.environ.get("NETMON_MARGIN_Y", "48"))
FONT_PT = os.environ.get("NETMON_FONT_PT", "12")

CSS = f"""
window {{ background-color: transparent; }}
#netmon {{
    background-color: rgba(12, 14, 18, 0.46);
    border-radius: 12px;
    padding: 12px 16px;
    color: #e8edf2;
    font-family: monospace;
    font-size: {FONT_PT}pt;
}}
#netmon .title {{ color: #7fd6ff; font-weight: bold; }}
#netmon .dim   {{ color: #9aa6b2; }}
"""

# net_monitor prints:  "  Down: <rate>   Up: <rate>   |  Session: ↓ <x>  ↑ <y>   "
RE_LINE = re.compile(
    r"Down:\s*(?P<down>.+?)\s{2,}Up:\s*(?P<up>.+?)\s{2,}\|"
    r"\s*Session:\s*(?P<sess>.+?)\s*$"
)


class Overlay:
    def __init__(self):
        self.win = Gtk.Window.new(Gtk.WindowType.TOPLEVEL)
        self.win.set_decorated(False)
        self.win.set_accept_focus(False)

        # RGBA visual + transparent CSS window background gives real
        # transparency without needing the pycairo<->GI bridge.
        screen = self.win.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            self.win.set_visual(visual)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_name("netmon")
        self.label = Gtk.Label()
        self.label.set_use_markup(True)
        self.label.set_xalign(0.0)
        self.label.set_markup(self._markup("…", "…", "starting…"))
        box.add(self.label)
        self.win.add(box)

        prov = Gtk.CssProvider()
        prov.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(
            screen, prov, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )

        # --- layer-shell: background layer, anchored, non-interactive --------
        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_namespace(self.win, "net_monitor_desktop")
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.BACKGROUND)
        GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.NONE)

        top = "top" in ANCHOR
        left = "left" in ANCHOR
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.TOP, top)
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.BOTTOM, not top)
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.LEFT, left)
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.RIGHT, not left)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.TOP, MARGIN_Y if top else 0)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.BOTTOM, 0 if top else MARGIN_Y)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.LEFT, MARGIN_X if left else 0)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.RIGHT, 0 if left else MARGIN_X)

        self.win.connect("realize", self._make_clickthrough)
        self.win.connect("destroy", lambda *_: Gtk.main_quit())

        self.proc = None

    # make pointer events pass through to the desktop (nothing selectable)
    def _make_clickthrough(self, *_):
        gdkwin = self.win.get_window()
        if gdkwin is not None:
            try:
                gdkwin.input_shape_combine_region(cairo.Region(), 0, 0)
            except Exception as exc:  # cairo<->GI bridge missing, etc.
                sys.stderr.write(f"click-through unavailable: {exc}\n")

    @staticmethod
    def _esc(s):
        return GLib.markup_escape_text(s)

    # Pango markup uses inline span attributes (not CSS classes).
    TITLE_FG = "#7fd6ff"
    DIM_FG = "#9aa6b2"

    def _markup(self, down, up, sess):
        e = self._esc
        t, d = self.TITLE_FG, self.DIM_FG
        return (
            f'<span foreground="{t}" weight="bold">⇅  Network</span>\n'
            f'<span foreground="{d}">Down</span>  {e(down)}\n'
            f'<span foreground="{d}">Up  </span>  {e(up)}\n'
            f'<span foreground="{d}">Sess</span>  {e(sess)}'
        )

    # --- read the child's single, \r-rewritten status line ------------------
    def _reader(self):
        buf = bytearray()
        while True:
            chunk = self.proc.stdout.read(256)
            if not chunk:
                break
            buf.extend(chunk)
            # split on both CR and LF; keep the last complete-ish segment
            parts = re.split(rb"[\r\n]", bytes(buf))
            buf = bytearray(parts[-1])          # retain the trailing partial
            for seg in parts[:-1]:
                text = seg.decode("utf-8", "replace").strip()
                if text and text.startswith("Down:") or "Down:" in text:
                    GLib.idle_add(self._update, text)

    def _update(self, text):
        m = RE_LINE.search(text)
        if m:
            self.label.set_markup(
                self._markup(m["down"].strip(), m["up"].strip(), m["sess"].strip())
            )
        else:
            self.label.set_markup(
                f'<span foreground="{self.TITLE_FG}" weight="bold">⇅  Network</span>\n'
                f'{self._esc(text)}'
            )
        return False

    def run(self):
        if not os.access(MONITOR, os.X_OK):
            sys.stderr.write(f"net_monitor not found/executable at {MONITOR}\n")
            return 1
        self.proc = subprocess.Popen(
            [MONITOR], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
        )
        t = threading.Thread(target=self._reader, daemon=True)
        t.start()
        self.win.show_all()
        Gtk.main()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        return 0


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    sys.exit(Overlay().run())


if __name__ == "__main__":
    main()
