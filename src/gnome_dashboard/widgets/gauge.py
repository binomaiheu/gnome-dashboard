"""A value shown against its range as an arc."""

from __future__ import annotations

import math

from ..draw import Painter
from ..theme import with_alpha
from ..util import format_value, is_number
from .base import Widget, match_threshold, parse_thresholds

_START = math.radians(150)   # lower left
_SWEEP = math.radians(240)


class Gauge(Widget):
    """An arc from ``min`` to ``max`` filled up to the current value."""

    default_size = (150.0, 140.0)
    defaults = {
        "source": None,
        "min": 0,
        "max": 100,
        "format": None,
        "unit": None,
        "thresholds": None,   # [{above: 80, status: warning, label: high}]
    }

    def setup(self):
        if not isinstance(self.opts["source"], str):
            raise ValueError("needs 'source'")
        if not (is_number(self.opts["min"]) and is_number(self.opts["max"])) \
                or self.opts["max"] <= self.opts["min"]:
            raise ValueError("'min' and 'max' must be numbers with max > min")
        self.thresholds = parse_thresholds(self.opts["thresholds"])

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        top = self.header(p, width)
        value = data.number(self.opts["source"])
        threshold = match_threshold(value, self.thresholds)
        color = theme.status(threshold["status"]) if threshold else self.color

        available = height - top
        label_height = p.line_height(theme.small) if threshold else 0.0
        thickness = max(5.0, min(width, available) * 0.07)
        # The 240 degree arc is 2r wide and 1.5r tall.
        radius = min((width - thickness) / 2, (available - label_height - thickness) / 1.5)
        if radius < 12:
            return
        cx = width / 2
        cy = top + thickness / 2 + radius

        p.arc(cx, cy, radius, _START, _START + _SWEEP, with_alpha(color, 0.24), thickness)
        if value is not None:
            low, high = self.opts["min"], self.opts["max"]
            fraction = max(0.0, min(1.0, (value - low) / (high - low)))
            if fraction > 0:
                p.arc(cx, cy, radius, _START, _START + _SWEEP * fraction, color, thickness)

        text = format_value(value, self.opts["format"])
        size = min(theme.large, radius * 0.62)
        inner = (radius - thickness) * 1.7
        text_width = p.measure(text, size, "semibold")[0]
        if text_width > inner:
            size *= inner / text_width
        p.text(text, cx, cy, size=size, weight="semibold", align="center", valign="middle")
        if self.opts["unit"] and value is not None:
            p.text(self.opts["unit"], cx, cy + size * 0.62, size=theme.small, color=theme.muted, align="center")
        if threshold:
            label = str(threshold["label"] or threshold["status"])
            label_width = p.measure(label, theme.small)[0]
            y = cy + radius * 0.5 + thickness / 2 + 2
            p.dot(cx - label_width / 2 - 7, y + label_height / 2, 3.0, color)
            p.text(label, cx + 3, y, size=theme.small, color=theme.muted, align="center")
