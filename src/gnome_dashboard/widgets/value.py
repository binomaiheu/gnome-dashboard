"""A single number with its label, and optionally its recent trend."""

from __future__ import annotations

from ..draw import Painter
from ..util import format_value, parse_duration
from .base import Widget, match_threshold, parse_thresholds
from .graph import sparkline


class Value(Widget):
    """The current value of one key, large, with an optional unit and trend line."""

    default_size = (200.0, 90.0)
    defaults = {
        "source": None,
        "format": None,        # e.g. "{:.1f}" or "{:bytes}"
        "unit": None,          # drawn smaller after the value
        "size": None,          # value text size in pixels; fits the box when unset
        "sparkline": None,     # a duration such as "10m" adds a trend line
        "thresholds": None,    # [{above: 80, status: warning, label: high}]
    }

    def setup(self):
        if not isinstance(self.opts["source"], str):
            raise ValueError("needs 'source'")
        self.thresholds = parse_thresholds(self.opts["thresholds"])
        self.trend = parse_duration(self.opts["sparkline"]) if self.opts["sparkline"] else 0.0

    def history_seconds(self):
        return self.trend

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        key = self.opts["source"]
        value = data.latest(key)
        threshold = match_threshold(data.number(key), self.thresholds)

        # Status is never colour alone: a dot plus its label, in the title row.
        status_text = None
        if threshold is not None:
            status_text = str(threshold["label"] or threshold["status"])
        top = self.header(p, width)
        if threshold is not None:
            row = p.line_height(theme.font_size)
            text_width, _ = p.text(status_text, width, row - p.line_height(theme.small),
                                   size=theme.small, color=theme.muted, align="right")
            p.dot(width - text_width - 9, row - p.line_height(theme.small) / 2, 3.5,
                  theme.status(threshold["status"]))
            top = max(top, row + 6)

        available = height - top
        trend_height = 0.0
        if self.trend and available > theme.large * 0.9 + 18:
            trend_height = min(available - theme.large * 1.1, 36.0)

        text = format_value(value, self.opts["format"])
        unit = self.opts["unit"] if value is not None else None
        size = self.opts["size"] or min(theme.large, max(theme.font_size, (available - trend_height) * 0.8))
        unit_size = max(theme.small, size * 0.45)
        unit_width = p.measure(unit, unit_size)[0] + 5 if unit else 0.0
        text_width = p.measure(text, size, "semibold")[0]
        if text_width + unit_width > width and text_width > 0:
            size = max(theme.small, size * (width - unit_width) / text_width)

        # Value and unit share a baseline.
        baseline = top + p.line_height(size) * 0.8
        drawn, _ = p.text(text, 0, baseline, size=size, weight="semibold", valign="baseline",
                          max_width=width - unit_width)
        if unit:
            p.text(unit, drawn + 5, baseline, size=unit_size, color=theme.muted, valign="baseline")

        if trend_height:
            sparkline(p, 0, height - trend_height, width, trend_height,
                      data.history(key, self.trend), data.now, self.trend,
                      theme.muted, self.color, theme.surface)
