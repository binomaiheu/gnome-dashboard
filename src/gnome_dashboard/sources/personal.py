"""Personal trackers: countdowns and values kept in files."""

from __future__ import annotations

import datetime as dt
import os

from .base import REQUIRED, Source
from ..util import human_duration, parse_time
from .web import parse_output


class Countdown(Source):
    """Time left until a date. Fields: seconds, days, hours, text, done, and
    ``fraction`` (0..1 elapsed) when ``since`` is given.

    ``to`` and ``since`` are dates or date-times, e.g. ``2027-06-01`` or
    ``2027-06-01T09:00``.
    """

    interval = 60.0
    defaults = {"to": REQUIRED, "since": None}

    def setup(self):
        self._target = parse_time(self.params["to"])
        self._since = parse_time(self.params["since"]) if self.params["since"] else None

    def poll(self):
        now = dt.datetime.now().timestamp()
        remaining = max(0.0, self._target - now)
        values = {
            "seconds": remaining,
            "days": int(remaining // 86400),
            "hours": remaining / 3600,
            "text": human_duration(remaining),
            "done": remaining <= 0,
        }
        if self._since is not None and self._target > self._since:
            values["fraction"] = min(1.0, max(0.0, (now - self._since) / (self._target - self._since)))
        return values


class File(Source):
    """Publishes the content of a file whenever it is polled.

    A number becomes ``value``, a JSON object one field per member, other text
    ``text`` (or ``lines`` and ``count`` with ``parse: lines``). Handy for
    trackers you update by hand or from another program.
    """

    interval = 30.0
    defaults = {"path": REQUIRED, "parse": "auto"}

    def poll(self):
        path = os.path.expanduser(str(self.params["path"]))
        with open(path, encoding="utf-8") as handle:
            values = parse_output(handle.read(), self.params["parse"])
        if isinstance(values, dict):
            values.setdefault("mtime", os.path.getmtime(path))
        return values
