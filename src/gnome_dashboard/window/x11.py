"""The X11 backend: a GTK 3 window in the desktop layer.

Marking the window as ``_NET_WM_WINDOW_TYPE_DESKTOP`` makes the window manager
keep it beneath every application window, on all workspaces, and out of the
dock, the overview and Alt-Tab. An RGBA visual makes it transparent, and an
empty input shape lets every click fall through to whatever is behind it.
"""

from __future__ import annotations

import cairo

from .._gi import gi
from ..layout import Rect
from .base import Backend, DrawCallback, Screen, Window

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402


def _clip_of(ctx) -> Rect | None:
    found, clip = Gdk.cairo_get_clip_rectangle(ctx)
    return Rect(clip.x, clip.y, clip.width, clip.height) if found else None


def _clear(ctx) -> None:
    ctx.save()
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.set_source_rgba(0, 0, 0, 0)
    ctx.paint()
    ctx.restore()


class GtkWindow(Window):
    """Shared plumbing: a GTK window that forwards its draw signal."""

    def __init__(self, draw: DrawCallback):
        self._draw = draw
        self.window = Gtk.Window()
        self.window.set_title("gnome-dashboard")
        self.window.set_app_paintable(True)
        visual = self.window.get_screen().get_rgba_visual()
        if visual is not None:
            self.window.set_visual(visual)
        self.window.connect("draw", self._on_draw)

    def background(self, ctx) -> None:
        _clear(ctx)

    def _on_draw(self, _widget, ctx) -> bool:
        self.background(ctx)
        self._draw(ctx, _clip_of(ctx))
        return True

    def queue_draw(self, rect: Rect | None = None) -> None:
        if rect is None:
            self.window.queue_draw()
        else:
            self.window.queue_draw_area(int(rect.x), int(rect.y), int(rect.w) + 1, int(rect.h) + 1)

    def destroy(self) -> None:
        self.window.destroy()


class DesktopWindow(GtkWindow):
    def __init__(self, screen: Screen, draw: DrawCallback):
        super().__init__(draw)
        window = self.window
        window.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        window.set_decorated(False)
        window.set_skip_taskbar_hint(True)
        window.set_skip_pager_hint(True)
        window.set_accept_focus(False)
        window.set_focus_on_map(False)
        window.set_keep_below(True)
        window.stick()
        geometry = screen.geometry
        window.move(int(geometry.x), int(geometry.y))
        window.set_default_size(int(geometry.w), int(geometry.h))
        # An empty input region: no part of the window takes pointer events. Set on
        # the widget (GTK re-applies it) and again once mapped, when the X window exists.
        window.input_shape_combine_region(cairo.Region())
        window.connect("map-event", self._on_mapped)
        window.show_all()

    @staticmethod
    def _on_mapped(window, _event) -> bool:
        window.get_window().input_shape_combine_region(cairo.Region(), 0, 0)
        return False


class X11Backend(Backend):
    name = "x11"

    def __init__(self):
        self.display = Gdk.Display.get_default()
        if self.display is None:
            raise RuntimeError("no display: is a graphical session running?")

    @staticmethod
    def supported() -> bool:
        try:
            gi.require_version("GdkX11", "3.0")
            from gi.repository import GdkX11
        except (ValueError, ImportError):
            return False
        return isinstance(Gdk.Display.get_default(), GdkX11.X11Display)

    def screens(self) -> list[Screen]:
        screens = []
        for index in range(self.display.get_n_monitors()):
            monitor = self.display.get_monitor(index)
            geometry = monitor.get_geometry()
            work = monitor.get_workarea()
            screens.append(Screen(
                key=str(index),
                name=monitor.get_model() or str(index),
                primary=monitor.is_primary(),
                geometry=Rect(geometry.x, geometry.y, geometry.width, geometry.height),
                workarea=Rect(work.x - geometry.x, work.y - geometry.y, work.width, work.height),
            ))
        return screens

    def create_window(self, screen: Screen, draw: DrawCallback) -> Window:
        return DesktopWindow(screen, draw)

    def on_screens_changed(self, callback) -> None:
        screen = self.display.get_default_screen()
        screen.connect("monitors-changed", lambda *_: callback())
        screen.connect("size-changed", lambda *_: callback())
        self.display.connect("monitor-added", lambda *_: callback())
        self.display.connect("monitor-removed", lambda *_: callback())
