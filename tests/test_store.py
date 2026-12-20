import time

from gnome_dashboard.store import DataStore


def test_update_flattens_nested_values_into_dotted_keys():
    store = DataStore()
    store.update("temps", {"coretemp": {"package": 61.0, "core_0": 58.0}, "max": 61.0})
    assert store.latest("temps.coretemp.package") == 61.0
    assert store.latest("temps.max") == 61.0
    # The mapping itself stays readable, for widgets that show every member.
    assert store.latest("temps.coretemp") == {"package": 61.0, "core_0": 58.0}


def test_bare_value_and_bare_key_mean_the_value_field():
    store = DataStore()
    store.update("answer", 42)
    assert store.latest("answer.value") == 42
    assert store.latest("answer") == 42


def test_history_keeps_numbers_only_and_filters_by_age():
    store = DataStore()
    now = time.time()
    store.update("s", {"n": 1, "text": "hello"}, ts=now - 100)
    store.update("s", {"n": 2, "text": "world"}, ts=now - 10)
    assert [v for _, v in store.history("s.n")] == [1.0, 2.0]
    assert [v for _, v in store.history("s.n", seconds=30, now=now)] == [2.0]
    assert store.history("s.text") == []
    assert store.latest("s.text") == "world"


def test_history_older_than_retention_is_dropped():
    store = DataStore(retention=60)
    now = time.time()
    store.update("s", {"n": 1}, ts=now - 300)
    store.update("s", {"n": 2}, ts=now)
    assert [v for _, v in store.history("s.n")] == [2.0]


def test_set_retention_extends_one_key():
    store = DataStore(retention=60)
    store.set_retention("s.n", 3600)
    now = time.time()
    store.update("s", {"n": 1, "m": 1}, ts=now - 300)
    store.update("s", {"n": 2, "m": 2}, ts=now)
    assert len(store.history("s.n")) == 2
    assert len(store.history("s.m")) == 1


def test_extend_backfills_sorted_and_sets_latest():
    store = DataStore(retention=3600)
    now = time.time()
    store.update("api", {"temp": 5.0}, ts=now - 50)
    store.extend("api", "temp", [(now - 10, 7.0), (now - 100, 3.0), (now - 50, 5.5)])
    history = store.history("api.temp")
    assert [v for _, v in history] == [3.0, 5.5, 7.0]       # sorted, duplicate timestamp replaced
    assert store.latest("api.temp") == 7.0


def test_extend_accepts_iso_and_millisecond_timestamps():
    store = DataStore(retention=10**10)
    store.extend("api", "v", [("2026-01-01T00:00:00+00:00", 1), (1767225660000, 2)])
    stamps = [ts for ts, _ in store.history("api.v")]
    assert stamps == [1767225600.0, 1767225660.0]


def test_out_of_order_update_is_merged_in_time_order():
    store = DataStore(retention=3600)
    now = time.time()
    store.update("s", {"n": 2}, ts=now)
    store.update("s", {"n": 1}, ts=now - 30)
    assert [v for _, v in store.history("s.n")] == [1.0, 2.0]


def test_subscribers_are_told_which_keys_changed():
    store = DataStore()
    seen = []
    store.subscribe(seen.append)
    store.update("cpu", {"total": 3.0})
    assert seen == [{"cpu.total"}]


def test_stale_when_source_errors_or_goes_quiet():
    store = DataStore()
    store.register_source("daq", interval=1.0, stale_after=5.0)
    assert not store.is_stale("daq.flow")                 # no data yet is "waiting", not stale
    store.update("daq", {"flow": 1.0})
    assert not store.is_stale("daq.flow")
    assert store.is_stale("daq.flow", now=time.time() + 6)
    store.set_error("daq", "boom")
    assert store.is_stale("daq.flow") and store.error("daq.flow") == "boom"
    store.update("daq", {"flow": 2.0})                    # a good reading clears the error
    assert not store.is_stale("daq.flow") and store.error("daq.flow") is None


def test_prune_forgets_removed_sources():
    store = DataStore()
    store.update("a", {"x": 1})
    store.update("b", {"x": 2})
    store.prune(["b"])
    assert store.latest("a.x") is None and store.latest("b.x") == 2
    assert store.keys() == ["b.x"]
