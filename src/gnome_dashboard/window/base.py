"""What a window backend has to provide.

A backend knows the monitors and can put one transparent, click-through,
always-below window on each. Everything else (layout, drawing, data) is
shared, so supporting another display server means writing one more of these.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..layout import Rect

#: Called with a Cairo context and the dirty rectangle (window pixels, or None for all).
DrawCallback = Callable[[Any, "Rect | None"], None]


@dataclass
class Screen:
    key: str            # stable identifier, used to match windows to layouts
    name: str           # connector or model name, e.g. "eDP-1"
    primary: bool
    geometry: Rect      # the monitor in desktop coordinates
    workarea: Rect      # the part not covered by panels and docks, relative to the monitor


class Window:
    def queue_draw(self, rect: Rect | None = None) -> None:
        raise NotImplementedError

    def destroy(self) -> None:
        raise NotImplementedError


class Backend:
    name = "base"

    def screens(self) -> list[Screen]:
        raise NotImplementedError

    def create_window(self, screen: Screen, draw: DrawCallback) -> Window:
        raise NotImplementedError

    def on_screens_changed(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` when monitors are added, removed or resized."""


def resolve_screen(spec: Any, screens: list[Screen]) -> Screen | None:
    """Pick the screen a ``monitor:`` setting refers to: ``primary``, an index,
    or a connector name. Falls back to the primary screen."""
    if not screens:
        return None
    primary = next((s for s in screens if s.primary), screens[0])
    if spec in (None, "primary"):
        return primary
    if isinstance(spec, int) and not isinstance(spec, bool):
        return screens[spec] if 0 <= spec < len(screens) else primary
    for screen in screens:
        if screen.name == str(spec) or screen.key == str(spec):
            return screen
    return primary
