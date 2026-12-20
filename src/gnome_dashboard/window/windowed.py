"""A debugging backend: the dashboard in an ordinary window.

Used by ``gnome-dashboard run --windowed``, and as the fallback where
desktop-layer windows are not available (Wayland sessions, for now).
"""

from __future__ import annotations

from ..layout import Rect
from .base import Backend, DrawCallback, Screen, Window
from .x11 import Gdk, GtkWindow


class PlainWindow(GtkWindow):
    def __init__(self, screen: Screen, draw: DrawCallback):
        super().__init__(draw)
        self.window.set_default_size(int(screen.geometry.w), int(screen.geometry.h))
        self.window.set_resizable(False)
        self.window.show_all()

    def background(self, ctx) -> None:
        # A stand-in for a dark wallpaper, so light text is readable.
        ctx.set_source_rgb(0.13, 0.15, 0.19)
        ctx.paint()


class WindowedBackend(Backend):
    name = "windowed"

    def __init__(self, on_close=None):
        self._on_close = on_close
        display = Gdk.Display.get_default()
        if display is None:
            raise RuntimeError("no display: is a graphical session running?")
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        work = monitor.get_workarea()
        # Slightly smaller than the work area so the window fits with its title bar.
        self._size = (max(640, work.width - 80), max(480, work.height - 120))

    def screens(self) -> list[Screen]:
        width, height = self._size
        return [Screen("window", "window", True, Rect(0, 0, width, height), Rect(0, 0, width, height))]

    def create_window(self, screen: Screen, draw: DrawCallback) -> Window:
        window = PlainWindow(screen, draw)
        if self._on_close is not None:
            window.window.connect("delete-event", lambda *_: (self._on_close(), False)[1])
        return window
