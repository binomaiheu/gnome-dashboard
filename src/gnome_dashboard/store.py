"""The data store: the latest value and a time-ordered history for every key.

Sources write into it, widgets read from it. Keys are ``<source id>.<field>``;
nested dicts are flattened to dotted keys (``temps.coretemp.package``).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .util import is_number, parse_time


@dataclass
class SourceState:
    """Health of one source, used to dim widgets whose data is stale."""

    interval: float | None = None
    stale_after: float | None = None
    last_update: float | None = None
    error: str | None = None
    fields: set[str] = field(default_factory=set)


def normalize_key(key: str) -> str:
    """A bare source id is shorthand for its ``value`` field."""
    return key if "." in key else f"{key}.value"


def source_of(key: str) -> str:
    return key.split(".", 1)[0]


class DataStore:
    def __init__(self, retention: float = 600.0, max_points: int = 20000):
        self.default_retention = retention
        self.max_points = max_points
        self._lock = threading.RLock()
        self._latest: dict[str, Any] = {}
        self._updated: dict[str, float] = {}
        self._history: dict[str, deque] = {}
        self._retention: dict[str, float] = {}
        self._sources: dict[str, SourceState] = {}
        self._subscribers: list[Callable[[set[str]], None]] = []

    # ------------------------------------------------------------------ writing

    def update(self, source_id: str, values: Any, ts: float | None = None) -> set[str]:
        """Store new values from a source. Returns the keys that were written."""
        ts = time.time() if ts is None else parse_time(ts)
        if not isinstance(values, dict):
            values = {"value": values}
        changed: set[str] = set()
        with self._lock:
            state = self._sources.setdefault(source_id, SourceState())
            state.last_update = time.time()
            state.error = None
            self._write(source_id, values, ts, changed, state)
        self._notify(changed)
        return changed

    def _write(self, prefix: str, values: dict, ts: float, changed: set[str], state: SourceState):
        for name, value in values.items():
            key = f"{prefix}.{name}"
            self._latest[key] = value
            self._updated[key] = ts
            changed.add(key)
            state.fields.add(key.split(".", 1)[1])
            if isinstance(value, dict):
                self._write(key, value, ts, changed, state)
            elif is_number(value) or isinstance(value, bool):
                self._append(key, ts, float(value))

    def _append(self, key: str, ts: float, value: float):
        history = self._history.get(key)
        if history is None:
            history = self._history[key] = deque(maxlen=self.max_points)
        if history and ts < history[-1][0]:
            # Out-of-order sample: fall back to a sorted merge.
            self._merge(key, [(ts, value)])
            return
        history.append((ts, value))
        self._trim(key, history)

    def extend(self, source_id: str, field_name: str, points: Iterable[tuple[Any, Any]]) -> None:
        """Load many ``(timestamp, value)`` points at once, e.g. to backfill a graph."""
        key = f"{source_id}.{field_name}"
        parsed = [(parse_time(t), float(v)) for t, v in points if is_number(v)]
        if not parsed:
            return
        with self._lock:
            state = self._sources.setdefault(source_id, SourceState())
            state.last_update = time.time()
            state.error = None
            state.fields.add(field_name)
            self._merge(key, parsed)
            last_ts, last_value = self._history[key][-1]
            self._latest[key] = last_value
            self._updated[key] = last_ts
        self._notify({key})

    def _merge(self, key: str, points: list[tuple[float, float]]):
        merged = dict(self._history.get(key, ()))
        merged.update(points)
        history = deque(sorted(merged.items()), maxlen=self.max_points)
        self._history[key] = history
        self._trim(key, history)

    def _trim(self, key: str, history: deque):
        cutoff = time.time() - self._retention.get(key, self.default_retention)
        while history and history[0][0] < cutoff:
            history.popleft()

    def set_retention(self, key: str, seconds: float) -> None:
        """Keep at least ``seconds`` of history for a key."""
        key = normalize_key(key)
        with self._lock:
            self._retention[key] = max(seconds, self._retention.get(key, 0.0))

    def reset_retention(self) -> None:
        with self._lock:
            self._retention.clear()

    # ------------------------------------------------------------------ sources

    def register_source(self, source_id: str, interval: float | None, stale_after: float | None):
        with self._lock:
            state = self._sources.setdefault(source_id, SourceState())
            state.interval = interval
            state.stale_after = stale_after
            state.error = None

    def set_error(self, source_id: str, message: str | None) -> None:
        with self._lock:
            state = self._sources.setdefault(source_id, SourceState())
            if state.error == message:
                return
            state.error = message
            keys = {k for k in self._latest if source_of(k) == source_id}
        self._notify(keys)

    def mark_ok(self, source_id: str) -> None:
        """A poll succeeded without producing new values."""
        with self._lock:
            state = self._sources.setdefault(source_id, SourceState())
            state.last_update = time.time()
            had_error = state.error is not None
            state.error = None
            keys = {k for k in self._latest if source_of(k) == source_id} if had_error else set()
        self._notify(keys)

    def source_state(self, source_id: str) -> SourceState | None:
        return self._sources.get(source_id)

    def prune(self, keep_sources: Iterable[str]) -> None:
        """Forget everything from sources that are no longer configured."""
        keep = set(keep_sources)
        with self._lock:
            for mapping in (self._latest, self._updated, self._history):
                for key in [k for k in mapping if source_of(k) not in keep]:
                    del mapping[key]
            for source_id in [s for s in self._sources if s not in keep]:
                del self._sources[source_id]

    # ------------------------------------------------------------------ reading

    def latest(self, key: str) -> Any:
        return self._latest.get(normalize_key(key))

    def updated(self, key: str) -> float | None:
        return self._updated.get(normalize_key(key))

    def history(self, key: str, seconds: float | None = None, now: float | None = None):
        """``(timestamp, value)`` pairs, oldest first, optionally only the last ``seconds``."""
        with self._lock:
            points = list(self._history.get(normalize_key(key), ()))
        if seconds is None:
            return points
        cutoff = (time.time() if now is None else now) - seconds
        return [p for p in points if p[0] >= cutoff]

    def keys(self, source_id: str | None = None) -> list[str]:
        with self._lock:
            return sorted(k for k in self._latest if source_id is None or source_of(k) == source_id)

    def is_stale(self, key: str, now: float | None = None) -> bool:
        """True when the source behind ``key`` is failing or has gone quiet."""
        state = self._sources.get(source_of(key))
        if state is None:
            return False
        if state.error:
            return True
        if state.last_update is None or state.stale_after is None:
            return False
        return (time.time() if now is None else now) - state.last_update > state.stale_after

    def error(self, key: str) -> str | None:
        state = self._sources.get(source_of(key))
        return state.error if state else None

    # ------------------------------------------------------------------ change events

    def subscribe(self, callback: Callable[[set[str]], None]) -> None:
        self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[set[str]], None]) -> None:
        if callback in self._subscribers:
            self._subscribers.remove(callback)

    def _notify(self, keys: set[str]) -> None:
        if not keys:
            return
        for callback in list(self._subscribers):
            callback(keys)
