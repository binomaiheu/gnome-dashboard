"""The dashboard itself, independent of any window system: the configured
sources, the widgets with their positions, and how to draw them."""

from __future__ import annotations

import difflib
import logging
import time
from typing import Any, Callable

from .config import Config, ConfigError
from .draw import Painter
from .layout import Node, Placement, Rect, place
from .plugins import Registry
from .sources.base import Source
from .store import DataStore, normalize_key, source_of
from .widgets.base import DataView, Widget

log = logging.getLogger(__name__)


def _suggest(name: str, known) -> str:
    close = difflib.get_close_matches(name, list(known), n=1)
    return f" (did you mean {close[0]!r}?)" if close else ""


class Dashboard:
    def __init__(self, config: Config, registry: Registry, store: DataStore | None = None):
        self.config = config
        self.theme = config.theme
        self.scale = config.scale
        self.store = store if store is not None else DataStore()
        self.registry = registry
        self.watch_paths: list = [config.path, *registry.plugin_dirs]   # files that trigger a reload
        self.sources: list[Source] = []
        self.error: str | None = None       # shown as a banner, e.g. after a failed reload
        self._placements: dict[Any, list[Placement]] = {}
        self._areas: dict[Any, Rect] = {}
        self._stale: dict[int, bool] = {}
        self._next_refresh: dict[int, float] = {}

        errors: list[str] = []
        self._build_sources(registry, errors)
        self._build_widgets(registry, errors)
        if errors:
            raise ConfigError(errors, config.path)

        self.store.default_retention = config.history
        self.store.reset_retention()
        for leaf in self.leaves():
            seconds = leaf.widget.history_seconds()
            if seconds > 0:
                for key in leaf.widget.keys():
                    self.store.set_retention(key, seconds * 1.05 + 5)

    # ------------------------------------------------------------------ building

    def _build_sources(self, registry: Registry, errors: list[str]) -> None:
        for spec in self.config.sources:
            cls = registry.sources.get(spec.type)
            if cls is None:
                failed = registry.failed_plugin(spec.type)
                if failed:
                    errors.append(f"{spec.path}.type: {spec.type!r} is unavailable because its {failed}")
                else:
                    errors.append(
                        f"{spec.path}.type: unknown source type {spec.type!r}"
                        f"{_suggest(spec.type, registry.sources)}; run 'gnome-dashboard list' to see all"
                    )
                continue
            problems = cls.check_params(spec.params)
            if problems:
                errors.extend(f"{spec.path}.params: {problem}" for problem in problems)
                continue
            try:
                source = cls(spec.id, spec.params, spec.interval)
            except Exception as exc:
                errors.append(f"{spec.path}: {type(exc).__name__}: {exc}")
                continue
            source.stale_after = spec.stale_after
            self.sources.append(source)

    def _build_widgets(self, registry: Registry, errors: list[str]) -> None:
        source_ids = {spec.id for spec in self.config.sources}
        for leaf in self.leaves():
            cls = registry.widgets.get(leaf.type)
            if cls is None:
                failed = registry.failed_plugin(leaf.type)
                if failed:
                    errors.append(f"{leaf.path}.type: {leaf.type!r} is unavailable because its {failed}")
                else:
                    known = list(registry.widgets) + ["column", "row"]
                    errors.append(
                        f"{leaf.path}.type: unknown widget type {leaf.type!r}{_suggest(leaf.type, known)}; "
                        f"run 'gnome-dashboard list' to see all"
                    )
                continue
            problems = cls.check_options(leaf.options)
            if problems:
                errors.extend(f"{leaf.path}: {problem}" for problem in problems)
                continue
            try:
                leaf.widget = cls(leaf.options, self.theme)
            except (ValueError, TypeError) as exc:
                errors.append(f"{leaf.path}: {exc}")
                continue
            for key in leaf.widget.keys():
                source_id = source_of(key)
                if source_id not in source_ids:
                    configured = ", ".join(sorted(source_ids)) or "none"
                    errors.append(
                        f"{leaf.path}: key {key!r} refers to source {source_id!r}, which is not "
                        f"configured{_suggest(source_id, source_ids)} (configured sources: {configured})"
                    )

    def leaves(self):
        for node in self.config.widgets:
            yield from node.leaves()

    def monitor_specs(self) -> list[Any]:
        """The distinct ``monitor`` settings in use, in order of appearance."""
        specs = []
        for node in self.config.widgets:
            spec = node.monitor if node.monitor is not None else self.config.monitor
            if spec not in specs:
                specs.append(spec)
        return specs or [self.config.monitor]

    # ------------------------------------------------------------------ layout

    def layout(self, areas: dict[Any, Rect], screen_for: Callable[[Any], Any]) -> None:
        """Position every widget. ``areas`` maps a screen key to the usable
        rectangle in window pixels; ``screen_for`` maps a monitor setting to a key."""
        scale = self.scale
        self._areas = {
            key: Rect(area.x / scale, area.y / scale, area.w / scale, area.h / scale)
            for key, area in areas.items()
        }
        self._placements = {key: [] for key in areas}

        def default_size(node: Node):
            return node.widget.default_size if node.widget is not None else (260.0, 110.0)

        for node in self.config.widgets:
            spec = node.monitor if node.monitor is not None else self.config.monitor
            key = screen_for(spec)
            if key not in self._areas:
                continue
            self._placements[key].extend(place(node, self._areas[key], default_size, self.theme.padding))

    def placements(self, screen: Any) -> list[Placement]:
        return self._placements.get(screen, [])

    def _device(self, rect: Rect) -> Rect:
        s = self.scale
        return Rect(rect.x * s - 1, rect.y * s - 1, rect.w * s + 2, rect.h * s + 2)

    # ------------------------------------------------------------------ drawing

    def draw(self, ctx, screen: Any, clip: Rect | None = None, now: float | None = None) -> None:
        """Draw one screen's widgets. ``clip`` (window pixels) skips widgets outside it."""
        data = DataView(self.store, now)
        painter = Painter(ctx, self.theme)
        ctx.save()
        ctx.scale(self.scale, self.scale)
        for placement in self.placements(screen):
            if clip is not None and not self._device(placement.rect).intersects(clip):
                continue
            node, rect = placement.node, placement.rect
            if node.is_container:
                if node.panel:
                    color = self.theme.panel if node.panel is True else self.theme.resolve(node.panel)
                    if color is not None:
                        painter.rect(rect.x, rect.y, rect.w, rect.h, color, radius=self.theme.radius)
            elif node.widget is not None:
                node.widget.render(ctx, rect, data, own_panel=not placement.in_panel)
        if self.error:
            self._draw_banner(painter, screen)
        ctx.restore()

    def _draw_banner(self, painter: Painter, screen: Any) -> None:
        area = self._areas.get(screen)
        if area is None:
            return
        theme = self.theme
        width = min(area.w - 40, 720)
        text = f"gnome-dashboard: {self.error}"
        _, height = painter.measure(text, theme.small, max_width=width - 34, wrap=True)
        x, y = area.x + 20, area.y + area.h - height - 36
        painter.rect(x, y, width, height + 16, (0.1, 0.1, 0.1, 0.85), radius=theme.radius)
        painter.dot(x + 14, y + 8 + painter.line_height(theme.small) / 2, 4, theme.critical)
        painter.text(text, x + 26, y + 8, size=theme.small, wrap=True, max_width=width - 34)

    # ------------------------------------------------------------------ redraw bookkeeping

    def rects_for_keys(self, keys: set[str]) -> dict[Any, list[Rect]]:
        """Window rectangles of the widgets showing any of ``keys``."""
        result: dict[Any, list[Rect]] = {}
        for screen, placements in self._placements.items():
            for placement in placements:
                widget = placement.node.widget
                if widget is None:
                    continue
                if any(normalize_key(key) in keys for key in widget.keys()):
                    result.setdefault(screen, []).append(self._device(placement.rect))
        return result

    def tick(self, now: float | None = None) -> dict[Any, list[Rect]]:
        """Rectangles needing a redraw for reasons other than new data: timed
        widgets (clocks, moving time axes) and widgets whose data just went stale."""
        now = time.time() if now is None else now
        result: dict[Any, list[Rect]] = {}
        for screen, placements in self._placements.items():
            for placement in placements:
                widget = placement.node.widget
                if widget is None:
                    continue
                redraw = False
                ident = id(widget)
                interval = widget.refresh_interval()
                if interval:
                    if now >= self._next_refresh.get(ident, 0.0):
                        self._next_refresh[ident] = now + interval
                        redraw = True
                stale = any(self.store.is_stale(normalize_key(key), now) for key in widget.keys())
                if stale != self._stale.get(ident, False):
                    self._stale[ident] = stale
                    redraw = True
                if redraw:
                    result.setdefault(screen, []).append(self._device(placement.rect))
        return result
