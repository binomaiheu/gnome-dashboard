"""A calendar grid of daily values: the classic habit or activity tracker."""

from __future__ import annotations

import datetime as dt

from ..draw import Painter
from ..util import is_number
from .base import Widget


def daily_values(value) -> dict[dt.date, float]:
    """Accepts ``{"2026-12-01": 3}``, ``[["2026-12-01", 3], ...]`` or
    ``[{"date": "2026-12-01", "value": 3}, ...]``."""
    pairs = []
    if isinstance(value, dict):
        pairs = list(value.items())
    elif isinstance(value, (list, tuple)):
        for row in value:
            if isinstance(row, dict):
                pairs.append((row.get("date"), row.get("value")))
            elif isinstance(row, (list, tuple)) and len(row) >= 2:
                pairs.append((row[0], row[1]))
    days: dict[dt.date, float] = {}
    for day, amount in pairs:
        try:
            if isinstance(day, dt.datetime):
                day = day.date()
            elif not isinstance(day, dt.date):
                day = dt.date.fromisoformat(str(day)[:10])
        except ValueError:
            continue
        if isinstance(amount, bool):
            amount = float(amount)
        if is_number(amount):
            days[day] = days.get(day, 0.0) + float(amount)
    return days


class Heatmap(Widget):
    """One cell per day, a column per week, most recent week on the right.
    Darker cells are lower values, lighter cells higher."""

    default_size = (300.0, 130.0)
    defaults = {
        "source": None,
        "weeks": None,        # columns to show; as many as fit when unset
        "max": None,          # value mapped to the lightest colour; automatic when unset
        "summary": True,      # "N of the last 30 days" beside the title
    }

    def setup(self):
        if not isinstance(self.opts["source"], str):
            raise ValueError("needs 'source'")

    def refresh_interval(self):
        return 600.0  # roll over to the new day

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        days = daily_values(data.latest(self.opts["source"]))
        today = dt.datetime.fromtimestamp(data.now).date()

        summary = None
        if self.opts["summary"]:
            recent = sum(1 for offset in range(30) if days.get(today - dt.timedelta(days=offset), 0) > 0)
            summary = f"{recent} of last 30 days"
        top = self.header(p, width, summary)

        size = theme.small
        gutter = p.measure("Wed", size)[0] + 6
        gap = 2.0
        cell = min(14.0, (height - top - 6 * gap) / 7)
        if cell < 3:
            return
        fit = int((width - gutter + gap) // (cell + gap))
        weeks = min(int(self.opts["weeks"]), fit) if self.opts["weeks"] else fit
        if weeks < 1:
            return

        for row, name in ((0, "Mon"), (2, "Wed"), (4, "Fri")):
            p.text(name, 0, top + row * (cell + gap) + cell / 2, size=size, color=theme.muted, valign="middle")

        peak = self.opts["max"] if is_number(self.opts["max"]) else max(days.values(), default=0.0)
        ramp = theme.sequential
        monday = today - dt.timedelta(days=today.weekday())
        first = monday - dt.timedelta(weeks=weeks - 1)
        for week in range(weeks):
            for weekday in range(7):
                day = first + dt.timedelta(weeks=week, days=weekday)
                if day > today:
                    continue
                amount = days.get(day, 0.0)
                if amount > 0 and peak > 0:
                    step = min(len(ramp) - 1, int(amount / peak * len(ramp) - 1e-9))
                    color = ramp[max(step, 0)]
                else:
                    color = theme.track
                p.rect(gutter + week * (cell + gap), top + weekday * (cell + gap), cell, cell,
                       color, radius=min(3.0, cell / 4))
