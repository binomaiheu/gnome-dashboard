"""Horizontal meters: several values against one range, or progress to a target."""

from __future__ import annotations

from ..draw import Painter
from ..util import format_value, is_number
from .base import Widget, match_threshold, normalize_entries, parse_thresholds


class Bar(Widget):
    """A row per value: label, meter, value. Rows share one range.

    Give ``items`` (keys, or ``{source, label}``), or one ``source`` whose value
    is a number, a list (one row per element) or a mapping (one row per entry).
    """

    default_size = (260.0, 110.0)
    defaults = {
        "source": None,
        "items": None,
        "min": 0,
        "max": 100,
        "format": None,
        "unit": None,
        "thresholds": None,
    }

    def setup(self):
        self.items = normalize_entries(self.opts["items"], "items")
        if not self.items and not isinstance(self.opts["source"], str):
            raise ValueError("needs 'items' or 'source'")
        if not (is_number(self.opts["min"]) and is_number(self.opts["max"])) \
                or self.opts["max"] <= self.opts["min"]:
            raise ValueError("'min' and 'max' must be numbers with max > min")
        self.thresholds = parse_thresholds(self.opts["thresholds"])

    def _rows(self, data) -> list[tuple[str, float | None]]:
        rows = []
        for entry in self.items:
            label = entry.get("label") or entry["source"].split(".", 1)[-1]
            rows.append((str(label), data.number(entry["source"])))
        if isinstance(self.opts["source"], str):
            value = data.latest(self.opts["source"])
            if isinstance(value, dict):
                rows.extend((str(k), float(v) if is_number(v) else None) for k, v in value.items())
            elif isinstance(value, (list, tuple)):
                rows.extend((str(i + 1), float(v) if is_number(v) else None) for i, v in enumerate(value))
            else:
                label = self.opts["source"].split(".", 1)[-1]
                rows.append((label, data.number(self.opts["source"])))
        return rows

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        top = self.header(p, width)
        rows = self._rows(data)
        if not rows:
            return
        size = theme.small
        line = p.line_height(size)
        available = height - top
        pitch = max(line + 2, min(line + 10, available / len(rows)))
        rows = rows[: max(1, int(available // pitch))]

        texts = [self.format(value) for _, value in rows]
        label_width = min(max(p.measure(label, size)[0] for label, _ in rows), width * 0.4)
        value_width = max(p.measure(text, size, "semibold", True)[0] for text in texts)
        meter_x = label_width + 8
        meter_width = width - meter_x - value_width - 8
        thickness = 6.0
        low, high = self.opts["min"], self.opts["max"]

        for index, ((label, value), text) in enumerate(zip(rows, texts)):
            middle = top + pitch * index + pitch / 2
            p.text(label, 0, middle, size=size, color=theme.muted, valign="middle", max_width=label_width)
            if meter_width > 10:
                threshold = match_threshold(value, self.thresholds)
                color = theme.status(threshold["status"]) if threshold else self.color
                fraction = 0.0 if value is None else (value - low) / (high - low)
                p.meter(meter_x, middle - thickness / 2, meter_width, thickness, fraction, color)
            p.text(text, width, middle, size=size, weight="semibold", align="right",
                   valign="middle", tabular=True)


class Progress(Widget):
    """Progress of one value towards a target."""

    default_size = (260.0, 80.0)
    defaults = {
        "source": None,
        "target": 100,        # a number, or a data key holding the target
        "min": 0,
        "format": None,
        "unit": None,
    }

    def setup(self):
        if not isinstance(self.opts["source"], str):
            raise ValueError("needs 'source'")
        target = self.opts["target"]
        if not (is_number(target) or isinstance(target, str)):
            raise ValueError("'target' must be a number or a data key")

    def keys(self):
        keys = [self.opts["source"]]
        if isinstance(self.opts["target"], str):
            keys.append(self.opts["target"])
        return keys

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        value = data.number(self.opts["source"])
        target = self.opts["target"]
        target = data.number(target) if isinstance(target, str) else float(target)
        low = float(self.opts["min"])
        fraction = None
        if value is not None and target is not None and target != low:
            fraction = (value - low) / (target - low)
        percent = format_value(None) if fraction is None else f"{fraction * 100:.0f}%"
        top = self.header(p, width, percent)

        thickness = 8.0
        p.meter(0, top + 2, width, thickness, fraction or 0.0,
                theme.good if fraction is not None and fraction >= 1 else self.color)
        detail = f"{self.format(value)} of {self.format(target)}"
        if fraction is not None and fraction >= 1:
            detail += " · done"
        p.text(detail, 0, top + thickness + 9, size=theme.small, color=theme.muted, max_width=width)
