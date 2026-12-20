"""Line graphs of values over time, plus the sparkline used by the value widget."""

from __future__ import annotations

import statistics

from ..draw import Painter, nice_ticks
from ..theme import with_alpha
from ..util import format_value, is_number, parse_duration, short_duration
from .base import Widget, normalize_entries


def decimate(points, start: float, span: float, buckets: int):
    """Average points that fall on the same pixel column."""
    if len(points) <= 2 * buckets or span <= 0:
        return points
    sums: dict[int, list[float]] = {}
    for ts, value in points:
        index = int((ts - start) * buckets / span)
        slot = sums.setdefault(index, [0.0, 0.0, 0])
        slot[0] += ts
        slot[1] += value
        slot[2] += 1
    return [(s[0] / s[2], s[1] / s[2]) for _, s in sorted(sums.items())]


def split_gaps(points):
    """Break a series where samples are missing, so a gap is not bridged by a line."""
    if len(points) < 3:
        return [points] if points else []
    steps = [b[0] - a[0] for a, b in zip(points, points[1:])]
    limit = max(statistics.median(steps) * 4, 1e-6)
    segments, current = [], [points[0]]
    for point, step in zip(points[1:], steps):
        if step > limit:
            segments.append(current)
            current = []
        current.append(point)
    segments.append(current)
    return segments


class Graph(Widget):
    """One or more values over time. All series share one vertical axis."""

    default_size = (320.0, 140.0)
    defaults = {
        "source": None,       # a single data key, or use `series`
        "series": None,       # list of keys or {source, label, color}
        "window": "5m",       # time span shown
        "min": None,          # axis limits; automatic when unset
        "max": None,
        "fill": True,         # faint area under each line
        "axis": True,         # value labels and gridlines
        "time_axis": True,    # "-5m ... now" labels under the plot
        "format": None,       # e.g. "{:.0f} %" or "{:rate}"
        "unit": None,
        "reference": None,    # {value: 80, label: "limit"} dashed reference line
    }

    def setup(self):
        entries = normalize_entries(self.opts["series"], "series")
        if isinstance(self.opts["source"], str):
            entries.insert(0, {"source": self.opts["source"]})
        if not entries:
            raise ValueError("needs 'source' or 'series'")
        self.series = entries
        self.window = parse_duration(self.opts["window"])
        if self.window <= 0:
            raise ValueError("window must be positive")
        for limit in ("min", "max"):
            if self.opts[limit] is not None and not is_number(self.opts[limit]):
                raise ValueError(f"{limit} must be a number")
        reference = self.opts["reference"]
        if reference is not None and not (isinstance(reference, dict) and is_number(reference.get("value"))):
            raise ValueError("reference must be a mapping with a numeric 'value'")

    def keys(self):
        return [entry["source"] for entry in self.series]

    def history_seconds(self):
        return self.window

    def refresh_interval(self):
        # Keep the time axis moving even when a source is slow: about one pixel per redraw.
        return max(1.0, min(self.window / 300.0, 30.0))

    def _label(self, entry) -> str:
        return str(entry.get("label") or entry["source"].split(".", 1)[-1])

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        colors = [
            theme.resolve(entry.get("color"), self.color if len(self.series) == 1 else theme.series(i))
            for i, entry in enumerate(self.series)
        ]
        latest = [data.number(entry["source"]) for entry in self.series]

        # Header: one series shows its current value beside the title; several get a legend.
        if len(self.series) == 1:
            top = self.header(p, width, self.format(latest[0]))
        else:
            top = self.header(p, width)
            top += self._legend(p, top, width, colors, latest)

        start = data.now - self.window
        histories = [data.history(entry["source"], self.window) for entry in self.series]
        values = [v for history in histories for _, v in history]

        # Vertical range: fixed limits win; filled areas grow from zero.
        low, high = self.opts["min"], self.opts["max"]
        data_low = min(values) if values else 0.0
        data_high = max(values) if values else 1.0
        reference = self.opts["reference"]
        if reference is not None:
            data_low, data_high = min(data_low, reference["value"]), max(data_high, reference["value"])
        auto_low = 0.0 if (self.opts["fill"] and data_low >= 0) else data_low
        range_low = low if low is not None else auto_low
        range_high = high if high is not None else data_high
        if range_high <= range_low:
            range_high = range_low + (abs(range_low) or 1.0)

        label_size = theme.small
        label_height = p.line_height(label_size)
        time_axis = self.opts["time_axis"]
        plot_bottom = height - (label_height + 3 if time_axis else 1)
        plot_top = top + (label_height / 2 if self.opts["axis"] else 2)
        plot_height = plot_bottom - plot_top
        if plot_height < 12:
            return

        fmt = str(self.opts["format"] or "")
        ticks = nice_ticks(range_low, range_high, max(2, min(4, int(plot_height // 30))),
                           binary=":bytes}" in fmt or ":rate}" in fmt)
        if low is None:
            range_low = ticks[0]
        if high is None:
            range_high = ticks[-1]
        ticks = [t for t in ticks if range_low - 1e-9 <= t <= range_high + 1e-9]

        plot_left = 0.0
        if self.opts["axis"]:
            tick_labels = [format_value(t, self.opts["format"]) for t in ticks]
            gutter = max((p.measure(label, label_size, tabular=True)[0] for label in tick_labels), default=0)
            plot_left = gutter + 6
        plot_width = width - plot_left - 5  # room for the end marker
        if plot_width < 20:
            return

        def to_x(ts):
            return plot_left + (ts - start) / self.window * plot_width

        def to_y(value):
            return plot_bottom - (value - range_low) / (range_high - range_low) * plot_height

        # Gridlines stay faint; the baseline is one step stronger.
        if self.opts["axis"]:
            for tick, label in zip(ticks, tick_labels):
                y = to_y(tick)
                p.hline(plot_left, plot_left + plot_width, y, theme.axis if tick == ticks[0] else theme.grid)
                p.text(label, plot_left - 6, y, size=label_size, color=theme.muted,
                       align="right", valign="middle", tabular=True)
        else:
            p.hline(plot_left, plot_left + plot_width, plot_bottom, theme.axis)

        if time_axis:
            p.text(f"-{short_duration(self.window)}", plot_left, height, size=label_size,
                   color=theme.muted, valign="bottom")
            p.text("now", plot_left + plot_width, height, size=label_size, color=theme.muted,
                   align="right", valign="bottom")

        if not values:
            p.text("waiting for data", plot_left + plot_width / 2, plot_top + plot_height / 2,
                   size=label_size, color=theme.muted, align="center", valign="middle")
            return

        ctx.save()
        ctx.rectangle(plot_left - 1, plot_top - 6, plot_width + 8, plot_height + 7)
        ctx.clip()

        if reference is not None:
            y = to_y(reference["value"])
            p.hline(plot_left, plot_left + plot_width, y, theme.muted, width=1.5, dash=(6, 4))
            name = reference.get("label")
            text = f"{name} {format_value(reference['value'], self.opts['format'])}" if name else \
                format_value(reference["value"], self.opts["format"])
            above = y - 2 - label_height >= plot_top - 4
            p.text(text, plot_left + 2, y - 2 if above else y + 3, size=label_size, color=theme.muted,
                   valign="bottom" if above else "top")

        ends = []
        for history, color in zip(histories, colors):
            points = decimate(history, start, self.window, max(int(plot_width), 1))
            for segment in split_gaps(points):
                path = [(to_x(ts), to_y(v)) for ts, v in segment]
                if self.opts["fill"] and len(path) > 1:
                    ctx.move_to(path[0][0], to_y(range_low))
                    for x, y in path:
                        ctx.line_to(x, y)
                    ctx.line_to(path[-1][0], to_y(range_low))
                    ctx.close_path()
                    p.color(with_alpha(color, 0.12))
                    ctx.fill()
                if len(path) == 1:
                    p.dot(path[0][0], path[0][1], 1.5, color)
                else:
                    p.polyline(path, color, 2.0)
            if points:
                ends.append((to_x(points[-1][0]), to_y(points[-1][1]), color))
        for x, y, color in ends:
            p.dot(x, y, 3.5, color, ring=theme.surface, ring_width=1.5)
        ctx.restore()

    def _legend(self, p: Painter, y: float, width: float, colors, latest) -> float:
        """A row of colour key + name + current value per series. Returns its height."""
        theme = self.theme
        size = theme.small
        row = p.line_height(size)
        x = 0.0
        for entry, color, value in zip(self.series, colors, latest):
            label = self._label(entry)
            value_text = self.format(value)
            needed = 14 + p.measure(label, size)[0] + 5 + p.measure(value_text, size, "semibold", True)[0]
            if x > 0 and x + needed > width:
                break
            p.rect(x, y + row / 2 - 1.5, 10, 3, color, radius=1.5)
            x += 14
            x += p.text(label, x, y, size=size, color=theme.muted)[0] + 5
            x += p.text(value_text, x, y, size=size, weight="semibold", tabular=True)[0] + 14
        return row + 6


def sparkline(p: Painter, x, y, width, height, points, now, window, line_color, end_color, ring):
    """A small unlabelled trend line with the current value marked."""
    if len(points) < 2 or width < 10 or height < 6:
        return
    start = now - window
    points = decimate(points, start, window, max(int(width), 1))
    values = [v for _, v in points]
    low, high = min(values), max(values)
    if high <= low:
        low, high = low - 1.0, high + 1.0
    usable = width - 5

    def place(ts, value):
        return (x + (ts - start) / window * usable, y + height - 3 - (value - low) / (high - low) * (height - 6))

    for segment in split_gaps(points):
        p.polyline([place(ts, v) for ts, v in segment], line_color, 1.5)
    end = place(*points[-1])
    p.dot(end[0], end[1], 3.0, end_color, ring=ring, ring_width=1.5)
