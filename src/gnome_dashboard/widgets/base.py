"""The widget API: how something is drawn on the desktop.

A widget is a class with ``defaults`` (its YAML options) and a ``draw`` method
that paints into a ``width`` x ``height`` box using a Cairo context::

    from gnome_dashboard import Widget
    from gnome_dashboard.draw import Painter

    class Level(Widget):
        defaults = {"source": None, "max": 100}

        def draw(self, ctx, width, height, data, theme):
            p = Painter(ctx, theme)
            value = data.number(self.opts["source"]) or 0
            p.meter(0, height / 2, width, 8, value / self.opts["max"], theme.accent)

or a function wrapped with ``@widget`` (see below).
"""

from __future__ import annotations

import difflib
import logging
import time
from typing import Any, Callable

from ..draw import Painter
from ..sources.base import REQUIRED
from ..store import DataStore, normalize_key
from ..theme import RGBA, Theme
from ..util import format_template, format_value, is_number, snake_case

log = logging.getLogger(__name__)

#: Options every widget accepts.
COMMON_OPTIONS = {"title": None, "panel": "theme", "padding": None, "color": None}

STALE_ALPHA = 0.45


class DataView:
    """Read-only access to the data store for one drawing pass."""

    def __init__(self, store: DataStore, now: float | None = None):
        self._store = store
        self.now = time.time() if now is None else now

    def latest(self, key: str | None, default: Any = None) -> Any:
        """The most recent value of a key, or ``default`` when there is none yet."""
        if not key:
            return default
        value = self._store.latest(key)
        return default if value is None else value

    def number(self, key: str | None) -> float | None:
        """The most recent value as a float, or None when missing or not numeric."""
        value = self.latest(key)
        if isinstance(value, bool):
            return float(value)
        return float(value) if is_number(value) else None

    def history(self, key: str, seconds: float) -> list[tuple[float, float]]:
        """``(timestamp, value)`` pairs from the last ``seconds``, oldest first."""
        return self._store.history(key, seconds, self.now)

    def stale(self, key: str) -> bool:
        return self._store.is_stale(key, self.now)

    def error(self, key: str) -> str | None:
        return self._store.error(key)

    def format(self, template: str) -> str:
        """Fill ``{source.field:spec}`` placeholders with current values."""
        return format_template(template, self.latest)


def normalize_entries(value: Any, what: str = "items") -> list[dict]:
    """Options like ``series`` and ``items`` take data keys or mappings with a
    ``source`` key plus per-entry settings. Returns a list of mappings."""
    if value is None:
        return []
    if isinstance(value, (str, dict)):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f"{what}: expected a list of data keys")
    entries = []
    for index, item in enumerate(value):
        if isinstance(item, str):
            entries.append({"source": item})
        elif isinstance(item, dict) and isinstance(item.get("source"), str):
            entries.append(dict(item))
        else:
            raise ValueError(f"{what}[{index}]: expected a data key or a mapping with 'source'")
    return entries


def parse_thresholds(value: Any) -> list[dict]:
    """``[{above: 80, status: warning, label: high}, ...]``; later entries win."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("thresholds: expected a list")
    parsed = []
    for index, item in enumerate(value):
        if not isinstance(item, dict) or not (("above" in item) ^ ("below" in item)):
            raise ValueError(f"thresholds[{index}]: needs exactly one of 'above' or 'below'")
        unknown = set(item) - {"above", "below", "status", "label"}
        if unknown:
            raise ValueError(f"thresholds[{index}]: unknown key {sorted(unknown)[0]!r}")
        limit = item.get("above", item.get("below"))
        if not is_number(limit):
            raise ValueError(f"thresholds[{index}]: limit must be a number")
        parsed.append(
            {
                "above": "above" in item,
                "limit": float(limit),
                "status": str(item.get("status", "warning")),
                "label": item.get("label"),
            }
        )
    return parsed


def match_threshold(value: float | None, thresholds: list[dict]) -> dict | None:
    if value is None:
        return None
    matched = None
    for threshold in thresholds:
        if (value > threshold["limit"]) if threshold["above"] else (value < threshold["limit"]):
            matched = threshold
    return matched


class Widget:
    #: Type name used in YAML. Defaults to the class name in snake_case.
    name: str | None = None
    #: Size in pixels when the YAML gives none.
    default_size: tuple[float, float] = (260.0, 110.0)
    #: Options accepted from YAML with their defaults.
    defaults: dict = {}

    def __init__(self, options: dict | None, theme: Theme):
        self.theme = theme
        self.opts = {**self.all_defaults(), **(options or {})}
        self._failed = False
        self.setup()

    # ---- override these -------------------------------------------------

    def setup(self) -> None:
        """Parse and check options once. Raise ValueError for bad ones."""

    def keys(self) -> list[str]:
        """Data keys this widget shows. Drives redraws and stale detection."""
        keys = []
        source = self.opts.get("source")
        if isinstance(source, str):
            keys.append(source)
        for option in ("series", "items"):
            try:
                keys.extend(entry["source"] for entry in normalize_entries(self.opts.get(option)))
            except ValueError:
                pass
        return keys

    def history_seconds(self) -> float:
        """How much history the store must keep for this widget's keys."""
        return 0.0

    def refresh_interval(self) -> float | None:
        """Seconds between redraws that happen regardless of new data."""
        return None

    def draw(self, ctx, width: float, height: float, data: DataView, theme: Theme) -> None:
        raise NotImplementedError

    # ---- helpers for subclasses -------------------------------------------

    @property
    def color(self) -> RGBA:
        return self.theme.resolve(self.opts.get("color"), self.theme.accent)

    def header(self, p: Painter, width: float, right: str | None = None) -> float:
        """Draw the title row (title left, optional value right). Returns its height."""
        title = self.opts.get("title")
        if not title and not right:
            return 0.0
        theme = self.theme
        row = p.line_height(theme.font_size)
        right_width = 0.0
        if right:
            right_width, _ = p.text(
                right, width, 0, size=theme.font_size, weight="semibold", align="right",
                tabular=True, max_width=width * (0.6 if title else 1.0),
            )
        if title:
            p.text(
                title, 0, row - p.line_height(theme.small), size=theme.small, color=theme.muted,
                weight="medium", max_width=max(width - right_width - 8, 10),
            )
        return row + 6

    def format(self, value: Any) -> str:
        """Format a value with the widget's ``format`` and ``unit`` options."""
        text = format_value(value, self.opts.get("format"))
        unit = self.opts.get("unit")
        return f"{text} {unit}" if unit and value is not None else text

    # ---- framework ----------------------------------------------------------

    @classmethod
    def type_name(cls) -> str:
        return cls.name or snake_case(cls.__name__)

    @classmethod
    def all_defaults(cls) -> dict:
        merged = dict(COMMON_OPTIONS)
        for klass in reversed(cls.__mro__):
            merged.update(vars(klass).get("defaults") or {})
        return merged

    @classmethod
    def check_options(cls, options: dict) -> list[str]:
        accepted = cls.all_defaults()
        errors = []
        for key in options:
            if key not in accepted:
                close = difflib.get_close_matches(str(key), list(accepted), n=1)
                hint = f" (did you mean {close[0]!r}?)" if close else ""
                errors.append(f"unknown option {key!r}{hint}; accepted: {', '.join(accepted)}")
        for key, default in accepted.items():
            if default is REQUIRED and key not in options:
                errors.append(f"missing required option {key!r}")
        return errors

    def panel_color(self, inherited: bool = True) -> RGBA | None:
        panel = self.opts.get("panel")
        if panel == "theme":
            return self.theme.panel if inherited else None
        if panel in (None, False, "none"):
            return None
        if panel is True:
            return self.theme.panel
        return self.theme.resolve(panel)

    def render(self, ctx, rect, data: DataView, own_panel: bool = True) -> None:
        """Draw the panel, then the content; dim it when its data is stale."""
        theme = self.theme
        p = Painter(ctx, theme)
        keys = [normalize_key(k) for k in self.keys()]
        stale = any(data.stale(k) for k in keys)
        error = next((e for e in (data.error(k) for k in keys) if e), None)

        ctx.save()
        ctx.rectangle(rect.x, rect.y, rect.w, rect.h)
        ctx.clip()
        ctx.translate(rect.x, rect.y)
        panel = self.panel_color(own_panel)
        if panel is not None:
            p.rect(0, 0, rect.w, rect.h, panel, radius=theme.radius)
        padding = self.opts.get("padding")
        if padding is None:
            padding = theme.padding if panel is not None else 0.0
        width, height = rect.w - 2 * padding, rect.h - 2 * padding
        ctx.translate(padding, padding)
        if width > 0 and height > 0:
            if stale:
                ctx.push_group()
            try:
                self.draw(ctx, width, height, data, theme)
            except Exception:
                if not self._failed:
                    log.exception("widget %r failed to draw", self.type_name())
                    self._failed = True
                ctx.new_path()
                p.text("widget error (see log)", 0, 0, size=theme.small, color=theme.muted, max_width=width)
            if stale:
                ctx.pop_group_to_source()
                ctx.paint_with_alpha(STALE_ALPHA)
            if error:
                # The source's error, on a backdrop so it stays readable over the content.
                marker = theme.small * 0.3
                line = p.line_height(theme.small)
                limit = width - marker * 2 - 11
                text_width = p.measure(error, theme.small, max_width=limit)[0]
                p.rect(-3, height - line - 2, text_width + marker * 2 + 14, line + 4,
                       (theme.surface[0], theme.surface[1], theme.surface[2], 0.85), radius=4)
                p.dot(marker + 2, height - line / 2, marker, theme.warning)
                p.text(error, marker * 2 + 7, height, size=theme.small, color=theme.color,
                       valign="bottom", max_width=limit)
        ctx.restore()


class _FunctionWidget(Widget):
    _fn: Callable

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        top = self.header(p, width)
        ctx.translate(0, top)
        type(self)._fn(ctx, width, height - top, data, self.opts, theme)


def widget(arg: Any = None, *, defaults: dict | None = None, size: tuple[float, float] | None = None,
           refresh: float | None = None, name: str | None = None):
    """Register a function ``fn(ctx, width, height, data, opts, theme)`` as a widget.

    ``defaults`` are its YAML options; ``source``, ``series`` and ``items``
    options are treated as data keys (they trigger redraws). ``refresh`` redraws
    it on a timer as well.
    """

    def register(fn: Callable):
        attrs = {
            "_fn": staticmethod(fn),
            "name": name or fn.__name__,
            "defaults": dict(defaults or {}),
            "__doc__": fn.__doc__,
            "__module__": fn.__module__,
        }
        if size is not None:
            attrs["default_size"] = (float(size[0]), float(size[1]))
        if refresh is not None:
            attrs["refresh_interval"] = lambda self: refresh
        fn.__gd_widget__ = type(fn.__name__, (_FunctionWidget,), attrs)
        return fn

    if callable(arg):
        return register(arg)
    if isinstance(arg, str):
        name = arg
    return register
