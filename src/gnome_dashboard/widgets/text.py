"""Free text with live values, and a clock."""

from __future__ import annotations

import datetime as dt

from ..draw import Painter
from ..util import template_keys
from .base import Widget


class Text(Widget):
    """Text with ``{source.field:format}`` placeholders, or the text value of a key.

    ``text: "CPU {cpu.total:.0f} %  ·  {mem.used:bytes}"`` or ``source: todo.text``.
    A key holding a list is shown one entry per line.
    """

    default_size = (260.0, 60.0)
    defaults = {
        "text": None,
        "source": None,
        "size": None,         # pixels; the theme's font size when unset
        "weight": "normal",   # normal, medium, semibold, bold
        "align": "left",      # left, center, right
        "muted": False,       # draw in the secondary text colour
    }

    def setup(self):
        if self.opts["text"] is None and not isinstance(self.opts["source"], str):
            raise ValueError("needs 'text' or 'source'")
        if self.opts["align"] not in ("left", "center", "right"):
            raise ValueError("align must be left, center or right")
        if self.opts["weight"] not in ("normal", "medium", "semibold", "bold"):
            raise ValueError("weight must be normal, medium, semibold or bold")

    def keys(self):
        keys = template_keys(str(self.opts["text"])) if self.opts["text"] is not None else []
        if isinstance(self.opts["source"], str):
            keys.append(self.opts["source"])
        return keys

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        top = self.header(p, width)
        if self.opts["text"] is not None:
            text = data.format(str(self.opts["text"]))
        else:
            value = data.latest(self.opts["source"])
            if isinstance(value, (list, tuple)):
                text = "\n".join(str(item) for item in value)
            else:
                text = "" if value is None else str(value)
        p.text(
            text, 0, top, size=self.opts["size"], weight=self.opts["weight"],
            color=theme.muted if self.opts["muted"] else theme.color,
            align=self.opts["align"], wrap=True, max_width=width, max_height=height - top,
        )


class Clock(Widget):
    """The time, with the date underneath. Formats are ``strftime`` patterns."""

    default_size = (220.0, 90.0)
    defaults = {
        "format": "%H:%M",
        "date_format": "%A %-d %B",   # set to null to hide the date
        "size": None,
        "align": "left",
    }

    def setup(self):
        if self.opts["align"] not in ("left", "center", "right"):
            raise ValueError("align must be left, center or right")

    def keys(self):
        return []

    def refresh_interval(self):
        return 1.0 if "%S" in str(self.opts["format"]) else 5.0

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        top = self.header(p, width)
        now = dt.datetime.fromtimestamp(data.now)
        align = self.opts["align"]
        x = {"left": 0.0, "center": width / 2, "right": width}[align]
        date_text = now.strftime(str(self.opts["date_format"])) if self.opts["date_format"] else None
        date_height = p.line_height(theme.font_size) if date_text else 0.0
        size = self.opts["size"] or min(theme.large * 1.6, max(theme.font_size, (height - top - date_height) * 0.85))
        _, drawn = p.text(now.strftime(str(self.opts["format"])), x, top, size=size, weight="semibold",
                          align=align, tabular=True)
        if date_text:
            p.text(date_text, x, top + drawn, size=theme.font_size, color=theme.muted, align=align)
