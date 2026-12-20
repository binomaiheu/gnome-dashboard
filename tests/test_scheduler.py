import threading
import time

from gnome_dashboard import Source, source
from gnome_dashboard.scheduler import Scheduler, backoff_delay
from gnome_dashboard.store import DataStore


def wait_for(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def run(sources, until, timeout=3.0):
    store = DataStore()
    scheduler = Scheduler(store)
    scheduler.start(sources)
    try:
        assert wait_for(lambda: until(store), timeout), "condition not reached in time"
    finally:
        scheduler.stop()
    return store


def test_function_source_is_polled_with_its_params():
    @source(interval=0.02)
    def reading(scale=1):
        return {"flow": 2 * scale}

    src = reading.__gd_source__("daq", {"scale": 5})
    store = run([src], lambda s: len(s.history("daq.flow")) >= 3)
    assert store.latest("daq.flow") == 10


def test_generator_function_is_a_streaming_source():
    @source
    def ticks():
        for n in range(1000):
            yield {"n": n}
            time.sleep(0.005)

    cls = ticks.__gd_source__
    assert cls.is_streaming()
    store = run([cls("t")], lambda s: (s.latest("t.n") or 0) >= 3)
    assert store.source_state("t").interval is None


def test_streaming_class_emits_until_stopped_and_close_is_called():
    closed = threading.Event()

    class Stream(Source):
        def run(self):
            n = 0
            while not self.wait(0.005):
                n += 1
                self.emit({"n": n})

        def close(self):
            closed.set()

    run([Stream("s")], lambda s: (s.latest("s.n") or 0) >= 3)
    assert closed.is_set()


def test_failing_source_is_reported_and_does_not_stop_others():
    class Broken(Source):
        interval = 0.02

        def poll(self):
            raise RuntimeError("sensor bus timeout")

    class Fine(Source):
        interval = 0.02

        def poll(self):
            return {"ok": 1}

    store = run([Broken("bad"), Fine("good")],
                lambda s: s.error("bad.x") is not None and len(s.history("good.ok")) >= 3)
    assert "sensor bus timeout" in store.error("bad.x")
    assert store.error("good.ok") is None


def test_source_recovers_after_a_failure():
    attempts = []

    class Flaky(Source):
        interval = 0.01

        def poll(self):
            attempts.append(1)
            if len(attempts) == 1:
                raise OSError("not ready")
            return {"v": len(attempts)}

    src = Flaky("f")
    store = DataStore()
    scheduler = Scheduler(store)
    # The retry delay is at least a second, so allow for it.
    scheduler.start([src])
    try:
        assert wait_for(lambda: store.error("f.v") is not None, 1.0)
        assert wait_for(lambda: store.latest("f.v") is not None, 4.0)
    finally:
        scheduler.stop()
    assert store.error("f.v") is None


def test_setup_failure_is_retried_before_polling():
    calls = {"setup": 0}

    class NeedsSetup(Source):
        interval = 0.01

        def setup(self):
            calls["setup"] += 1
            if calls["setup"] == 1:
                raise ConnectionError("device offline")

        def poll(self):
            return {"v": 1}

    store = run([NeedsSetup("n")], lambda s: s.latest("n.v") == 1, timeout=4.0)
    assert calls["setup"] == 2
    assert store.error("n.v") is None


def test_a_slow_poll_never_overlaps_itself():
    active = {"now": 0, "max": 0}

    class Slow(Source):
        interval = 0.001

        def poll(self):
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
            time.sleep(0.03)
            active["now"] -= 1
            return {"v": 1}

    run([Slow("slow")], lambda s: len(s.history("slow.v")) >= 4)
    assert active["max"] == 1


def test_nothing_is_published_after_stop():
    class Stream(Source):
        def run(self):
            while True:
                self.emit({"n": time.monotonic()})
                time.sleep(0.005)       # ignores the stop request on purpose

    store = DataStore()
    scheduler = Scheduler(store)
    scheduler.start([Stream("s")])
    assert wait_for(lambda: store.latest("s.n") is not None)
    scheduler.stop(timeout=0.05)
    last = store.latest("s.n")
    time.sleep(0.05)
    assert store.latest("s.n") == last


def test_stale_after_defaults_from_interval_and_can_be_overridden():
    class Polled(Source):
        interval = 60.0

        def poll(self):
            return {"v": 1}

    default, custom = Polled("a"), Polled("b")
    custom.stale_after = 7.0
    store = run([default, custom], lambda s: s.latest("b.v") == 1)
    assert store.source_state("a").stale_after == 180.0
    assert store.source_state("b").stale_after == 7.0


def test_posted_calls_go_through_the_given_function():
    posted = []

    class Once(Source):
        interval = 60.0

        def poll(self):
            return {"v": 1}

    store = DataStore()
    scheduler = Scheduler(store, post=lambda fn, *args: posted.append((fn, args)))
    scheduler.start([Once("o")])
    assert wait_for(lambda: len(posted) >= 1)
    scheduler.stop()
    assert store.latest("o.v") is None          # nothing reaches the store until the poster runs it
    fn, args = posted[0]
    fn(*args)
    assert store.latest("o.v") == 1


def test_backoff_grows_and_is_capped():
    assert backoff_delay(5, 1) == 10
    assert backoff_delay(5, 3) == 40
    assert backoff_delay(5, 30) == 300
    assert backoff_delay(0.01, 1) == 2          # short intervals still wait a sensible time
    assert backoff_delay(900, 1) == 900         # never retries more slowly than the interval
