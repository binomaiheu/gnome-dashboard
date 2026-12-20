import datetime as dt
import time
from pathlib import Path

import cairo
import pytest

from gnome_dashboard.config import load_config, parse_config
from gnome_dashboard.dashboard import Dashboard
from gnome_dashboard.layout import Rect
from gnome_dashboard.plugins import Registry
from gnome_dashboard.store import DataStore
from gnome_dashboard.theme import Theme
from gnome_dashboard.widgets import BUILTIN
from gnome_dashboard.widgets.base import DataView, match_threshold, parse_thresholds
from gnome_dashboard.widgets.graph import decimate, split_gaps
from gnome_dashboard.widgets.heatmap import daily_values

PROJECT = Path(__file__).resolve().parent.parent
NOW = time.time()

# One realistic set of options per built-in widget type.
CASES = {
    "text": {"text": "CPU {s.n:.0f} %  mem {s.bytes:bytes}  {s.missing}"},
    "value": {"source": "s.n", "title": "Flow", "unit": "l/s", "sparkline": "5m",
              "thresholds": [{"above": 10, "status": "warning", "label": "high"}]},
    "graph": {"title": "Two series", "window": "5m", "format": "{:rate}",
              "series": ["s.n", {"source": "s.m", "label": "other"}],
              "reference": {"value": 30, "label": "limit"}},
    "gauge": {"source": "s.n", "title": "Gauge", "thresholds": [{"above": 10, "status": "critical"}]},
    "bar": {"title": "Bars", "items": [{"source": "s.n", "label": "one"}, "s.m"], "source": "s.cores"},
    "progress": {"source": "s.n", "target": "s.m", "title": "Progress"},
    "status": {"title": "Services", "items": [
        {"source": "s.up", "label": "up", "detail": "s.n", "format": "{:.0f} ms"},
        {"source": "s.down", "label": "down"}, {"source": "s.missing", "label": "unknown"}]},
    "table": {"source": "s.rows", "title": "Rows",
              "columns": [{"key": "name"}, {"key": "cpu", "title": "CPU", "format": "{:.1f} %"}]},
    "heatmap": {"source": "s.days", "title": "Habit"},
    "clock": {"format": "%H:%M:%S"},
}


def filled_store():
    store = DataStore(retention=3600)
    for age in range(300, 0, -5):
        store.update("s", {"n": 20 + age % 17, "m": 40 - age % 11}, ts=NOW - age)
    today = dt.date.today()
    store.update("s", {
        "bytes": 3.2 * 1024**3, "cores": [10, 55, 90], "up": True, "down": False,
        "rows": [{"name": "python", "cpu": 12.5}, {"name": "gnome-shell", "cpu": 3.0}],
        "days": {(today - dt.timedelta(days=d)).isoformat(): d % 4 for d in range(60)},
    })
    return store


def render(cls, options, store, size=(320, 160)):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, *size)
    ctx = cairo.Context(surface)
    widget = cls(options, Theme(font="Sans 10"))
    widget.render(ctx, Rect(0, 0, *size), DataView(store, NOW))
    surface.flush()
    return widget, bytes(surface.get_data())


def test_every_builtin_widget_has_a_case():
    assert {cls.type_name() for cls in BUILTIN} == set(CASES)


@pytest.mark.parametrize("cls", BUILTIN, ids=lambda cls: cls.type_name())
def test_widget_draws_with_data(cls):
    widget, pixels = render(cls, CASES[cls.type_name()], filled_store())
    assert not widget._failed
    assert any(pixels), "nothing was drawn"


@pytest.mark.parametrize("cls", BUILTIN, ids=lambda cls: cls.type_name())
def test_widget_draws_before_any_data_has_arrived(cls):
    widget, _ = render(cls, CASES[cls.type_name()], DataStore())
    assert not widget._failed


@pytest.mark.parametrize("cls", BUILTIN, ids=lambda cls: cls.type_name())
@pytest.mark.parametrize("size", [(40, 20), (120, 60), (900, 500)])
def test_widget_copes_with_any_size(cls, size):
    widget, _ = render(cls, CASES[cls.type_name()], filled_store(), size)
    assert not widget._failed


@pytest.mark.parametrize("cls", BUILTIN, ids=lambda cls: cls.type_name())
def test_widget_copes_with_values_of_the_wrong_kind(cls):
    store = DataStore()
    store.update("s", {key: "not a number" for key in
                       ("n", "m", "bytes", "cores", "up", "down", "rows", "days")})
    widget, _ = render(cls, CASES[cls.type_name()], store)
    assert not widget._failed


def test_stale_data_is_drawn_dimmer():
    store = filled_store()
    _, fresh = render(BUILTIN[1], {"source": "s.n", "panel": "none"}, store)
    store.set_error("s", "sensor bus timeout")
    _, stale = render(BUILTIN[1], {"source": "s.n", "panel": "none"}, store)
    # Compare the value's own pixels (top rows); the error line is added below it.
    width = 320 * 4
    assert sum(fresh[: width * 60]) > sum(stale[: width * 60]) > 0


def test_a_widget_that_raises_shows_an_error_instead_of_crashing_the_dashboard():
    from gnome_dashboard.widgets.base import Widget

    class Exploding(Widget):
        def draw(self, ctx, width, height, data, theme):
            raise ZeroDivisionError("bug in a custom widget")

    widget, pixels = render(Exploding, {}, DataStore())
    assert widget._failed and any(pixels)


def test_thresholds_later_entries_win():
    thresholds = parse_thresholds([
        {"above": 70, "status": "warning", "label": "warm"},
        {"above": 90, "status": "critical", "label": "hot"},
        {"below": 5, "status": "serious"},
    ])
    assert match_threshold(50, thresholds) is None
    assert match_threshold(80, thresholds)["label"] == "warm"
    assert match_threshold(95, thresholds)["label"] == "hot"
    assert match_threshold(1, thresholds)["status"] == "serious"
    assert match_threshold(None, thresholds) is None


def test_graph_breaks_the_line_across_missing_samples():
    points = [(t, 1.0) for t in range(0, 50, 5)] + [(t, 1.0) for t in range(200, 250, 5)]
    assert [len(segment) for segment in split_gaps(points)] == [10, 10]
    assert split_gaps([]) == []


def test_graph_averages_points_sharing_a_pixel():
    points = [(float(t), float(t % 2)) for t in range(1000)]
    reduced = decimate(points, 0.0, 1000.0, 100)
    assert len(reduced) == 100
    assert all(abs(value - 0.5) < 1e-9 for _, value in reduced)
    assert decimate(points[:50], 0.0, 1000.0, 100) == points[:50]        # few points are left alone


def test_heatmap_accepts_the_common_shapes_of_daily_data():
    day = dt.date(2026, 12, 1)
    assert daily_values({"2026-12-01": 3, "bad": 1}) == {day: 3.0}
    assert daily_values([["2026-12-01", 2], ["2026-12-01T18:30:00", 1]]) == {day: 3.0}
    assert daily_values([{"date": day, "value": True}]) == {day: 1.0}
    assert daily_values("nonsense") == {}


def draw_dashboard(dashboard, size=(1920, 988)):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, *size)
    dashboard.layout({"image": Rect(0, 0, *size)}, lambda spec: "image")
    dashboard.draw(cairo.Context(surface), "image")
    return surface


def test_starter_config_is_valid_and_draws(registry):
    config = load_config(PROJECT / "src" / "gnome_dashboard" / "starter.yaml")
    dashboard = Dashboard(config, registry)
    draw_dashboard(dashboard)
    assert not any(leaf.widget._failed for leaf in dashboard.leaves())


def test_example_config_is_valid_and_draws():
    config = load_config(PROJECT / "examples" / "dashboard.yaml")
    registry = Registry().load_builtins()
    for directory in config.plugin_dirs:
        registry.load_plugin_dir(directory)
    assert registry.errors == []
    dashboard = Dashboard(config, registry)
    draw_dashboard(dashboard)
    assert not any(leaf.widget._failed for leaf in dashboard.leaves())
    # Nothing in the example may hang off the screen or overlap another group.
    tops = [p.rect for p in dashboard.placements("image") if p.node.path.count(".") == 0]
    for rect in tops:
        assert rect.x >= 0 and rect.y >= 0 and rect.x + rect.w <= 1920 and rect.y + rect.h <= 988
    for i, a in enumerate(tops):
        assert not any(a.intersects(b) for b in tops[i + 1:])


def test_redraw_rectangles_follow_the_keys_and_the_scale(registry):
    config = parse_config({
        "scale": 2,
        "sources": {"cpu": "cpu", "mem": "memory"},
        "widgets": [
            {"type": "value", "source": "cpu.total", "size": [100, 50], "offset": [10, 10]},
            {"type": "value", "source": "mem.percent", "size": [100, 50], "offset": [10, 100]},
        ],
    })
    dashboard = Dashboard(config, registry)
    dashboard.layout({"a": Rect(0, 0, 1000, 1000)}, lambda spec: "a")
    rects = dashboard.rects_for_keys({"cpu.total"})["a"]
    assert rects == [Rect(19, 19, 202, 102)]               # 2x scale, plus a pixel of margin
    assert dashboard.rects_for_keys({"other.key"}) == {}


def test_tick_redraws_clocks_and_widgets_that_just_went_stale(registry):
    config = parse_config({
        "sources": {"cpu": "cpu"},
        "widgets": [{"type": "clock"}, {"type": "value", "source": "cpu.total", "offset": [0, 200]}],
    })
    dashboard = Dashboard(config, registry)
    dashboard.layout({"a": Rect(0, 0, 1000, 1000)}, lambda spec: "a")
    assert len(dashboard.tick(NOW)["a"]) == 1               # the clock
    assert dashboard.tick(NOW + 0.1) == {}                  # not due again yet
    dashboard.store.update("cpu", {"total": 1.0})
    dashboard.store.set_error("cpu", "gone")
    assert len(dashboard.tick(NOW + 0.2)["a"]) == 1         # the value widget turned stale
    assert dashboard.tick(NOW + 0.3) == {}
