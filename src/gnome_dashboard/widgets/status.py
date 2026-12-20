"""Up/down lights for services, hosts or any true/false value."""

from __future__ import annotations

from ..draw import Painter
from ..util import format_value
from .base import Widget, normalize_entries


class Status(Widget):
    """A row per item: status mark, label, state word.

    Items are data keys or ``{source, label, detail, format}`` where ``detail``
    is a second key shown beside the state (for example a latency).
    A truthy value is up, a falsy one is down, no value yet is unknown.
    """

    default_size = (240.0, 110.0)
    defaults = {
        "source": None,
        "items": None,
        "up_text": "up",
        "down_text": "down",
        "unknown_text": "unknown",
    }

    def setup(self):
        self.items = normalize_entries(self.opts["items"], "items")
        if isinstance(self.opts["source"], str):
            self.items.insert(0, {"source": self.opts["source"]})
        if not self.items:
            raise ValueError("needs 'items' or 'source'")
        for index, entry in enumerate(self.items):
            unknown = set(entry) - {"source", "label", "detail", "format"}
            if unknown:
                raise ValueError(f"items[{index}]: unknown key {sorted(unknown)[0]!r}")

    def keys(self):
        keys = [entry["source"] for entry in self.items]
        keys += [entry["detail"] for entry in self.items if isinstance(entry.get("detail"), str)]
        return keys

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        top = self.header(p, width)
        size = theme.font_size
        line = p.line_height(size)
        pitch = max(line + 2, min(line + 8, (height - top) / len(self.items)))
        radius = 4.0
        for index, entry in enumerate(self.items[: max(1, int((height - top) // pitch))]):
            middle = top + pitch * index + pitch / 2
            value = data.latest(entry["source"])
            # Shape differs as well as colour: filled = up, ring = down, faint ring = unknown.
            if value is None:
                state = self.opts["unknown_text"]
                p.ring(radius, middle, radius - 1, theme.muted, 1.5)
            elif value:
                state = self.opts["up_text"]
                p.dot(radius, middle, radius, theme.good)
            else:
                state = self.opts["down_text"]
                p.ring(radius, middle, radius - 1, theme.critical, 2.5)
            detail_key = entry.get("detail")
            if value and detail_key and data.latest(detail_key) is not None:
                state = f"{state} · {format_value(data.latest(detail_key), entry.get('format'))}"
            state_width, _ = p.text(state, width, middle, size=theme.small, color=theme.muted,
                                    align="right", valign="middle", tabular=True)
            label = entry.get("label") or entry["source"].split(".", 1)[-1]
            p.text(str(label), radius * 2 + 8, middle, size=size, valign="middle",
                   max_width=max(width - radius * 2 - 16 - state_width, 10))
