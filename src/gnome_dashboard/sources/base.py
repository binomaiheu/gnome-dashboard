"""The source API: how a monitoring script hands values to the dashboard.

Two ways to write one.

A plain function, polled on an interval::

    from gnome_dashboard import source

    @source(interval=10)
    def daq(host="10.0.0.5"):
        return {"flow": 12.3, "level": 1.82}

A class, for state or for data that arrives on its own schedule::

    from gnome_dashboard import Source

    class Logger(Source):
        defaults = {"port": "/dev/ttyUSB0"}

        def run(self):                      # streaming: runs in its own thread
            for line in open(self.params["port"]):
                if self.stopped:
                    break
                self.emit({"value": float(line)})

Override ``poll()`` for a polled source or ``run()`` for a streaming one.
"""

from __future__ import annotations

import inspect
import logging
import threading
from typing import Any, Callable, Iterable

from ..util import snake_case


class _Required:
    def __repr__(self):
        return "REQUIRED"


#: Use as a value in ``defaults`` for a parameter the YAML must provide.
REQUIRED = _Required()


class Source:
    #: Type name used in YAML. Defaults to the class name in snake_case.
    name: str | None = None
    #: Seconds between polls unless the YAML sets ``interval``.
    interval: float = 5.0
    #: Parameters accepted from YAML with their defaults. ``None`` accepts anything.
    defaults: dict | None = None

    def __init__(self, source_id: str, params: dict | None = None, interval: float | None = None):
        self.id = source_id
        self.params = {**(self.defaults or {}), **(params or {})}
        if interval is not None:
            self.interval = interval
        self.log = logging.getLogger(f"gnome_dashboard.source.{source_id}")
        self._stop = threading.Event()
        self._sink = None

    # ---- override these -------------------------------------------------

    def setup(self) -> None:
        """Called once in the worker thread before the first poll or run."""

    def poll(self) -> Any:
        """Return a dict of values (or a single value). Called every ``interval``."""
        raise NotImplementedError

    def run(self) -> None:
        """Long-running loop for streaming sources. Call ``self.emit`` as data arrives."""
        raise NotImplementedError

    def close(self) -> None:
        """Release resources. For streaming sources this is called from another
        thread on shutdown or reload, so use it to unblock ``run()``."""

    # ---- use these ------------------------------------------------------

    def emit(self, values: Any, ts: Any = None) -> None:
        """Publish values. A dict publishes one key per entry; nested dicts become
        dotted keys; a bare value is published as ``value``."""
        if self._sink is not None and not self._stop.is_set():
            self._sink.update(self.id, values, ts)

    def emit_series(self, field: str, points: Iterable[tuple[Any, Any]]) -> None:
        """Publish many ``(timestamp, value)`` points for one field at once."""
        if self._sink is not None and not self._stop.is_set():
            self._sink.extend(self.id, field, list(points))

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def wait(self, seconds: float | None) -> bool:
        """Sleep, but wake immediately on shutdown. Returns True when stopping."""
        return self._stop.wait(seconds)

    # ---- introspection --------------------------------------------------

    @classmethod
    def type_name(cls) -> str:
        return cls.name or snake_case(cls.__name__)

    @classmethod
    def is_streaming(cls) -> bool:
        return cls.run is not Source.run

    @classmethod
    def is_concrete(cls) -> bool:
        return cls.run is not Source.run or cls.poll is not Source.poll

    @classmethod
    def check_params(cls, params: dict) -> list[str]:
        """Problems with the YAML params for this source type."""
        if cls.defaults is None:
            return []
        errors = []
        for key in params:
            if key not in cls.defaults:
                import difflib

                close = difflib.get_close_matches(str(key), [str(k) for k in cls.defaults], n=1)
                hint = f" (did you mean {close[0]!r}?)" if close else ""
                accepted = ", ".join(str(k) for k in cls.defaults) or "none"
                errors.append(f"unknown parameter {key!r}{hint}; accepted: {accepted}")
        for key, default in cls.defaults.items():
            if default is REQUIRED and key not in params:
                errors.append(f"missing required parameter {key!r}")
        return errors


class _FunctionSource(Source):
    _fn: Callable

    def poll(self):
        return type(self)._fn(**self.params)


class _GeneratorSource(Source):
    _fn: Callable

    def run(self):
        for values in type(self)._fn(**self.params):
            if self.stopped:
                break
            if values is not None:
                self.emit(values)


def source(arg: Any = None, *, interval: float | None = None, name: str | None = None):
    """Register a function as a source.

    A normal function is polled every ``interval`` seconds and returns the values.
    A generator function is a streaming source: every ``yield`` publishes values.
    The function's keyword arguments are its YAML ``params``.
    """

    def register(fn: Callable):
        signature = inspect.signature(fn)
        defaults: dict | None = {}
        for parameter in signature.parameters.values():
            if parameter.kind is inspect.Parameter.VAR_KEYWORD:
                defaults = None
                break
            if parameter.kind is inspect.Parameter.VAR_POSITIONAL:
                continue
            defaults[parameter.name] = (
                REQUIRED if parameter.default is inspect.Parameter.empty else parameter.default
            )
        base = _GeneratorSource if inspect.isgeneratorfunction(fn) else _FunctionSource
        attrs = {
            "_fn": staticmethod(fn),
            "name": name or fn.__name__,
            "defaults": defaults,
            "__doc__": fn.__doc__,
            "__module__": fn.__module__,
        }
        if interval is not None:
            attrs["interval"] = float(interval)
        fn.__gd_source__ = type(fn.__name__, (base,), attrs)
        return fn

    if callable(arg):
        return register(arg)
    if isinstance(arg, str):
        name = arg
    return register
