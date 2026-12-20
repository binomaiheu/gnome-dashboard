import datetime as dt
import http.server
import json
import socket
import sqlite3
import sys
import threading
import time
import types

import pytest

from gnome_dashboard.sources import mqtt as mqtt_module
from gnome_dashboard.sources.personal import Countdown, File
from gnome_dashboard.sources.sqlite import Sqlite
from gnome_dashboard.sources.status import HttpCheck, SystemdUnit, TcpCheck
from gnome_dashboard.sources.system import Battery, Cpu, Disk, Memory, Network, Processes, Sensors
from gnome_dashboard.sources.web import Command, HttpJson, parse_output
from gnome_dashboard.store import DataStore
from gnome_dashboard.util import dig, format_template, format_value, parse_duration, parse_time


class Sink:
    """Collects what a source publishes, like the scheduler's sink but direct."""

    def __init__(self):
        self.store = DataStore(retention=10**10)

    def update(self, source_id, values, ts):
        self.store.update(source_id, values, ts)

    def extend(self, source_id, field, points):
        self.store.extend(source_id, field, points)


def polled(cls, params=None, source_id="s"):
    source = cls(source_id, params or {})
    assert cls.check_params(params or {}) == []
    source._sink = Sink()
    source.setup()
    values = source.poll()
    if values is not None:
        source.emit(values)
    return source._sink.store


# --------------------------------------------------------------------------- helpers


def test_durations_and_timestamps():
    assert [parse_duration(v) for v in (30, "30s", "5m", "2h", "1d", "250ms")] == [30, 30, 300, 7200, 86400, 0.25]
    with pytest.raises(ValueError):
        parse_duration("soon")
    assert parse_time(1767225600) == 1767225600.0
    assert parse_time(1767225600000) == 1767225600.0                 # milliseconds
    assert parse_time("2026-01-01T00:00:00Z") == 1767225600.0
    assert parse_time(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)) == 1767225600.0


def test_value_formatting():
    assert format_value(None) == "—"
    assert format_value(1234.5) == "1,234" or format_value(1234.5) == "1,235"
    assert format_value(12.345) == "12.3"
    assert format_value(3.14159, "{:.2f} m") == "3.14 m"
    assert format_value(None, "{:.2f} m") == "—"
    assert format_value(3.5 * 1024**3, "{:bytes}") == "3.5 GiB"
    assert format_value(50 * 1024, "{:rate}") == "50 KiB/s"
    assert format_value(93784, "{:duration}") == "1d 2h"
    assert format_value(12900, "{:compact}") == "12.9K"
    assert format_value("text", "{:.1f}") == "text"                  # wrong type never raises
    assert format_value(0.97, "{:.0%}") == "97%"


def test_templates_look_up_dotted_keys_and_tolerate_missing_ones():
    values = {"cpu.total": 12.34, "mem.used": 2 * 1024**3}
    assert format_template("CPU {cpu.total:.0f} % / {mem.used:bytes} / {nope.x}", values.get) == \
        "CPU 12 % / 2 GiB / —"
    assert format_template("broken {", values.get).startswith("[bad template")


def test_dig_follows_dicts_and_lists():
    document = {"data": [{"points": [[1, 2.5]]}], "current": {"temp": 4}}
    assert dig(document, "current.temp") == 4
    assert dig(document, "data.0.points.0.1") == 2.5
    with pytest.raises(KeyError, match="no field 'missing'"):
        dig(document, "current.missing")


def test_parse_output_modes():
    assert parse_output("42.5\n") == {"value": 42.5}
    assert parse_output("21,5 °C") == {"value": 21.5}
    assert parse_output('{"a": 1}') == {"a": 1}
    assert parse_output("all good") == {"text": "all good"}
    assert parse_output("a\n\nb\n", "lines") == {"lines": ["a", "b"], "count": 2}
    assert parse_output("7", "text") == {"text": "7"}
    with pytest.raises(ValueError):
        parse_output("nope", "number")


# --------------------------------------------------------------------------- system


def test_system_sources_report_plausible_values():
    cpu = polled(Cpu)
    assert 0 <= cpu.latest("s.total") <= 100
    assert len(cpu.latest("s.cores")) == cpu.latest("s.count") >= 1

    memory = polled(Memory)
    assert 0 < memory.latest("s.used") < memory.latest("s.total")

    disk = polled(Disk, {"paths": ["/"]})
    assert 0 <= disk.latest("s.root.percent") <= 100

    assert polled(Network).latest("s.rx_total") >= 0
    assert polled(Battery).latest("s.present") in (True, False)
    polled(Sensors)        # may be empty on a machine without sensors, but must not raise

    top = polled(Processes, {"count": 3}).latest("s.top")
    assert len(top) == 3 and set(top[0]) == {"name", "pid", "cpu", "memory"}


def test_network_rates_need_two_polls_and_unknown_interface_is_an_error():
    source = Network("n", {})
    source.setup()
    assert "rx_rate" not in source.poll()
    time.sleep(0.05)
    assert source.poll()["rx_rate"] >= 0
    bad = Network("n", {"interface": "no-such-nic0"})
    bad.setup()
    with pytest.raises(RuntimeError, match="no interface 'no-such-nic0'"):
        bad.poll()


# --------------------------------------------------------------------------- web


@pytest.fixture
def server():
    """A local HTTP server: /data returns JSON, /missing returns 404."""
    document = {
        "current": {"temp": 4.5},
        "hourly": {"time": [1767225600, 1767229200], "temp": [3.0, 4.0]},
        "rows": [{"t": "2026-01-01T02:00:00Z", "v": 9.0}],
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(document).encode() if self.path == "/data" else b"nope"
            self.send_response(200 if self.path == "/data" else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_http_json_fields_and_series(server):
    store = polled(HttpJson, {
        "url": f"{server}/data",
        "fields": {"temperature": "current.temp"},
        "series": {
            "hourly": {"time": "hourly.time", "value": "hourly.temp"},       # parallel lists
            "level": {"rows": "rows", "time": "t", "value": "v"},            # list of rows
        },
    })
    assert store.latest("s.temperature") == 4.5
    assert store.history("s.hourly") == [(1767225600.0, 3.0), (1767229200.0, 4.0)]
    assert store.history("s.level") == [(1767232800.0, 9.0)]


def test_http_json_without_fields_publishes_the_document(server):
    assert polled(HttpJson, {"url": f"{server}/data"}).latest("s.current.temp") == 4.5


def test_http_json_reports_a_bad_path(server):
    source = HttpJson("s", {"url": f"{server}/data", "fields": {"x": "current.nope"}})
    with pytest.raises(KeyError, match="no field 'nope'"):
        source.poll()


def test_http_check_up_down_and_unreachable(server):
    store = polled(HttpCheck, {"targets": {"ok": f"{server}/data", "gone": f"{server}/missing",
                                           "dead": "http://127.0.0.1:1/"}})
    assert store.latest("s.ok.up") is True and store.latest("s.ok.status") == 200
    assert store.latest("s.ok.latency_ms") > 0
    assert store.latest("s.gone.up") is False and store.latest("s.gone.status") == 404
    assert store.latest("s.dead.up") is False and store.latest("s.dead.error")


def test_tcp_check_single_target():
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    try:
        assert polled(TcpCheck, {"address": f"127.0.0.1:{port}"}).latest("s.up") is True
    finally:
        listener.close()
    assert polled(TcpCheck, {"address": f"127.0.0.1:{port}"}).latest("s.up") is False
    assert polled(TcpCheck, {"address": "no-port"}).latest("s.error").startswith("address must be host:port")


def test_check_without_a_target_fails_in_setup():
    with pytest.raises(ValueError, match="needs 'unit' or 'targets'"):
        SystemdUnit("s", {}).setup()


def test_command_parses_output_and_reports_failure():
    assert polled(Command, {"command": "echo 21.5"}).latest("s.value") == 21.5
    assert polled(Command, {"command": ["printf", '{"a": {"b": 2}}']}).latest("s.a.b") == 2
    failing = Command("s", {"command": "echo broken >&2; exit 3"})
    with pytest.raises(RuntimeError, match="exit status 3: broken"):
        failing.poll()


# --------------------------------------------------------------------------- personal


def test_countdown_fields():
    target = dt.datetime.now() + dt.timedelta(days=2, hours=3, minutes=1)
    store = polled(Countdown, {"to": target.isoformat(), "since": (target - dt.timedelta(days=10)).isoformat()})
    assert store.latest("s.days") == 2
    assert store.latest("s.text") == "2d 3h"
    assert store.latest("s.done") is False
    assert 0.78 < store.latest("s.fraction") < 0.79
    assert polled(Countdown, {"to": "2020-01-01"}).latest("s.done") is True


def test_file_source(tmp_path):
    path = tmp_path / "weight.txt"
    path.write_text("72.4 kg\n")
    assert polled(File, {"path": str(path)}).latest("s.value") == 72.4
    path.write_text("buy milk\ncall the plumber\n")
    store = polled(File, {"path": str(path), "parse": "lines"})
    assert store.latest("s.lines") == ["buy milk", "call the plumber"] and store.latest("s.count") == 2
    with pytest.raises(FileNotFoundError):
        File("s", {"path": str(tmp_path / "missing.txt")}).poll()


# --------------------------------------------------------------------------- sqlite


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "data.db"
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("CREATE TABLE m (ts REAL, level REAL, flow REAL)")
        connection.executemany("INSERT INTO m VALUES (?, ?, ?)",
                               [(1767225600, 1.0, 10.0), (1767225660, 1.5, None), (1767225720, 2.0, 12.0)])
    connection.close()
    return str(path)


def test_sqlite_row_rows_and_series(database):
    row = polled(Sqlite, {"path": database, "query": "SELECT COUNT(*) AS n, MAX(level) AS top FROM m"})
    assert row.latest("s.n") == 3 and row.latest("s.top") == 2.0

    rows = polled(Sqlite, {"path": database, "query": "SELECT ts, level FROM m ORDER BY ts", "mode": "rows"})
    assert rows.latest("s.count") == 3 and rows.latest("s.rows")[0] == {"ts": 1767225600.0, "level": 1.0}

    series = polled(Sqlite, {"path": database, "query": "SELECT ts, level, flow FROM m", "mode": "series"})
    assert [v for _, v in series.history("s.level")] == [1.0, 1.5, 2.0]
    assert [v for _, v in series.history("s.flow")] == [10.0, 12.0]            # NULLs are skipped
    assert series.latest("s.level") == 2.0


def test_sqlite_is_read_only_and_reports_a_missing_file(database, tmp_path):
    source = Sqlite("s", {"path": database, "query": "DELETE FROM m"})
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        source.poll()
    with pytest.raises(FileNotFoundError):
        Sqlite("s", {"path": str(tmp_path / "none.db"), "query": "SELECT 1"}).poll()
    with pytest.raises(ValueError, match="mode must be"):
        Sqlite("s", {"path": database, "query": "SELECT 1", "mode": "table"}).setup()


# --------------------------------------------------------------------------- mqtt


class FakeMessage:
    def __init__(self, topic, payload):
        self.topic, self.payload = topic, payload


def fake_paho(messages, lose_connection_after=None):
    """Just enough of paho.mqtt.client to drive the source."""
    module = types.SimpleNamespace(MQTT_ERR_SUCCESS=0, error_string=lambda code: f"code {code}")
    module.topic_matches_sub = lambda sub, topic: (
        sub == topic or (sub.endswith("/#") and topic.startswith(sub[:-1]))
    )
    module.subscribed = []

    class Client:
        def connect(self, host, port, keepalive):
            module.connected_to = (host, port)
            self._pending = list(messages)
            self._loops = 0

        def subscribe(self, topic):
            module.subscribed.append(topic)

        def loop(self, timeout):
            if self._loops == 0:
                self.on_connect(self, None, {}, 0)
            self._loops += 1
            if self._pending:
                self.on_message(self, None, self._pending.pop(0))
                return 0
            if lose_connection_after is not None:
                return 7 if self._loops > lose_connection_after else 0
            module.source._stop.set()        # nothing left to deliver: end the test's run()
            return 0

        def disconnect(self):
            module.disconnected = True

    module.Client = Client
    return module


def run_mqtt(monkeypatch, params, messages, **fake_options):
    module = fake_paho(messages, **fake_options)
    package = types.ModuleType("paho")
    package.mqtt = types.ModuleType("paho.mqtt")
    package.mqtt.client = module
    monkeypatch.setitem(sys.modules, "paho", package)
    monkeypatch.setitem(sys.modules, "paho.mqtt", package.mqtt)
    monkeypatch.setitem(sys.modules, "paho.mqtt.client", module)
    source = mqtt_module.Mqtt("mq", params)
    module.source = source
    sink = Sink()
    source.emit = lambda values, ts=None: sink.update("mq", values, ts)     # keep emitting after stop
    source.setup()
    return source, module, sink.store


def test_mqtt_routes_topics_to_fields_and_decodes_payloads(monkeypatch):
    source, module, store = run_mqtt(
        monkeypatch,
        {"host": "broker.test", "port": 1884,
         "topics": {"temp": "lab/temp", "state": "lab/state", "all": "plant/#", "label": "lab/name"}},
        [FakeMessage("lab/temp", b"21.5"), FakeMessage("lab/state", b'{"pump": true, "rpm": 1450}'),
         FakeMessage("plant/line1/flow", b"12"), FakeMessage("lab/name", b"north wing")],
    )
    source.run()
    assert module.connected_to == ("broker.test", 1884)
    assert sorted(module.subscribed) == ["lab/name", "lab/state", "lab/temp", "plant/#"]
    assert store.latest("mq.temp") == 21.5
    assert store.latest("mq.state.rpm") == 1450 and store.latest("mq.state.pump") is True
    assert store.latest("mq.all.plant_line1_flow") == 12.0
    assert store.latest("mq.label") == "north wing"
    assert module.disconnected


def test_mqtt_raises_when_the_connection_drops_so_the_scheduler_retries(monkeypatch):
    source, module, _ = run_mqtt(monkeypatch, {"topics": ["lab/temp"]}, [], lose_connection_after=1)
    with pytest.raises(ConnectionError, match="lost connection"):
        source.run()
    assert module.subscribed == ["lab/temp"] and module.disconnected


def test_mqtt_without_paho_explains_how_to_install_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "paho", None)
    with pytest.raises(RuntimeError, match="needs paho-mqtt"):
        mqtt_module.Mqtt("mq", {"topics": {"t": "a/b"}}).setup()
