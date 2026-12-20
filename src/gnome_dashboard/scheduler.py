"""Runs sources in worker threads and delivers their values to the data store.

Every source gets its own daemon thread, so a slow or hung script only ever
delays itself. A source that raises is retried with exponential backoff and its
error is recorded in the store, which is what dims the widgets bound to it.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Iterable

from .sources.base import Source
from .store import DataStore

log = logging.getLogger(__name__)

MAX_BACKOFF = 300.0


def backoff_delay(interval: float, failures: int) -> float:
    """Seconds to wait after the n-th consecutive failure."""
    base = max(interval, 1.0)
    return max(interval, min(base * 2 ** min(failures, 10), MAX_BACKOFF))


class _Sink:
    """What ``Source.emit`` writes to: forwards to the store on the main thread."""

    def __init__(self, store: DataStore, post: Callable[..., Any]):
        self._store = store
        self._post = post

    def update(self, source_id, values, ts):
        self._post(self._store.update, source_id, values, ts)

    def extend(self, source_id, field, points):
        self._post(self._store.extend, source_id, field, points)

    def error(self, source_id, message):
        self._post(self._store.set_error, source_id, message)

    def ok(self, source_id):
        self._post(self._store.mark_ok, source_id)


def _call_directly(fn, *args):
    fn(*args)


class Scheduler:
    """``post`` marshals a call onto the thread that owns the store (the GTK main
    loop in the app). Without it, calls go straight to the store, which is
    thread-safe on its own."""

    def __init__(self, store: DataStore, post: Callable[..., Any] | None = None):
        self._store = store
        self._sink = _Sink(store, post or _call_directly)
        self._threads: list[tuple[Source, threading.Thread]] = []

    def start(self, sources: Iterable[Source]) -> None:
        for src in sources:
            streaming = src.is_streaming()
            stale_after = getattr(src, "stale_after", None)
            if stale_after is None and not streaming:
                stale_after = max(3 * src.interval, src.interval + 10.0)
            self._store.register_source(src.id, None if streaming else src.interval, stale_after)
            src._sink = self._sink
            target = self._run_streaming if streaming else self._run_polled
            thread = threading.Thread(target=target, args=(src,), name=f"source-{src.id}", daemon=True)
            self._threads.append((src, thread))
            thread.start()

    def stop(self, timeout: float = 1.0) -> None:
        """Ask every source to stop. Threads still blocked in user code are
        abandoned (they are daemon threads and can no longer publish)."""
        for src, _ in self._threads:
            src._stop.set()
        for src, _ in self._threads:
            if src.is_streaming():
                self._safely(src, src.close, "close")
        deadline = time.monotonic() + timeout
        for _, thread in self._threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        self._threads.clear()

    # ------------------------------------------------------------------ workers

    def _run_polled(self, src: Source) -> None:
        failures = 0
        ready = False
        while not src.stopped:
            started = time.monotonic()
            try:
                if not ready:
                    src.setup()
                    ready = True
                values = src.poll()
                if values is None:
                    self._sink.ok(src.id)
                else:
                    src.emit(values)
                if failures:
                    src.log.info("recovered after %d failed attempt(s)", failures)
                failures = 0
                delay = src.interval - (time.monotonic() - started)
            except Exception as exc:  # a broken script must never take the dashboard down
                failures += 1
                self._report(src, exc, failures)
                delay = backoff_delay(src.interval, failures)
            if src.wait(max(delay, 0.0)):
                break
        self._safely(src, src.close, "close")

    def _run_streaming(self, src: Source) -> None:
        failures = 0
        while not src.stopped:
            started = time.monotonic()
            try:
                src.setup()
                src.run()
                if src.stopped:
                    break
                raise RuntimeError("the stream ended (run() or the generator returned); restarting it")
            except Exception as exc:
                if src.stopped:
                    break
                # A long healthy run means this is a fresh problem, not a retry loop.
                failures = 1 if time.monotonic() - started > 60 else failures + 1
                self._report(src, exc, failures)
                if src.wait(backoff_delay(5.0, failures)):
                    break

    def _report(self, src: Source, exc: Exception, failures: int) -> None:
        if src.stopped:
            return
        message = f"{type(exc).__name__}: {exc}"
        if failures == 1:
            src.log.warning("failed: %s", message, exc_info=not isinstance(exc, (OSError, RuntimeError)))
        else:
            src.log.debug("still failing (attempt %d): %s", failures, message)
        self._sink.error(src.id, message)

    @staticmethod
    def _safely(src: Source, fn: Callable[[], None], what: str) -> None:
        try:
            fn()
        except Exception:
            src.log.warning("error in %s()", what, exc_info=True)
