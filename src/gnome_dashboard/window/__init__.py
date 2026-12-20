"""Window backends. Importing this package initialises GTK."""

from __future__ import annotations

import logging

from .base import Backend, Screen, Window, resolve_screen

log = logging.getLogger(__name__)

__all__ = ["Backend", "Screen", "Window", "resolve_screen", "get_backend"]


def get_backend(windowed: bool = False, on_close=None) -> Backend:
    from .windowed import WindowedBackend
    from .x11 import X11Backend

    if windowed:
        return WindowedBackend(on_close)
    if X11Backend.supported():
        return X11Backend()
    log.warning(
        "this is not an X11 session: desktop-layer windows are only implemented for X11, "
        "so the dashboard opens in a normal window"
    )
    return WindowedBackend(on_close)
