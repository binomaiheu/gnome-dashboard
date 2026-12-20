import pytest

from gnome_dashboard.config import ConfigError, load_config, parse_config
from gnome_dashboard.dashboard import Dashboard
from gnome_dashboard.plugins import Registry


def errors_of(data, registry=None):
    with pytest.raises(ConfigError) as caught:
        config = parse_config(data)
        Dashboard(config, registry or Registry().load_builtins())
    return caught.value.errors


def test_minimal_config_builds_sources_and_widgets(registry):
    config = parse_config({
        "sources": {"cpu": {"type": "cpu", "interval": "2s"}},
        "widgets": [{"type": "graph", "source": "cpu.total", "window": "5m"}],
    })
    dashboard = Dashboard(config, registry)
    assert [s.id for s in dashboard.sources] == ["cpu"]
    assert dashboard.sources[0].interval == 2.0
    assert [leaf.type for leaf in dashboard.leaves()] == ["graph"]


def test_source_can_be_given_as_just_its_type(registry):
    config = parse_config({"sources": {"mem": "memory"}, "widgets": []})
    assert Dashboard(config, registry).sources[0].interval == 5.0     # the type's default


def test_all_problems_are_reported_together():
    errors = errors_of({
        "sorces": {},
        "theme": {"accent": "blue"},
        "sources": {"my source": {"type": "cpu"}, "x": {"interval": 5}},
        "widgets": [{"type": "graph", "anchor": "upper-left", "offset": [1]}, {"title": "no type"}],
    })
    text = "\n".join(errors)
    assert "sorces: unknown top-level setting" in text
    assert "theme.accent: not a colour" in text
    assert "sources.my source: a source id may only contain" in text
    assert "sources.x: needs a 'type'" in text
    assert "widgets[0].anchor: unknown anchor 'upper-left'" in text
    assert "widgets[0].offset: expected [x, y]" in text
    assert "widgets[1]: needs a 'type'" in text


def test_unknown_types_suggest_the_nearest_name():
    errors = errors_of({
        "sources": {"m": {"type": "memry"}},
        "widgets": [{"type": "guage", "source": "m.percent"}],
    })
    assert any("unknown source type 'memry' (did you mean 'memory'?)" in e for e in errors)
    assert any("unknown widget type 'guage' (did you mean 'gauge'?)" in e for e in errors)


def test_misspelt_widget_option_names_the_yaml_path():
    errors = errors_of({
        "sources": {"cpu": "cpu"},
        "widgets": [{"type": "column", "children": [
            {"type": "graph", "source": "cpu.total", "windw": "5m"},
        ]}],
    })
    assert errors == [e for e in errors if e.startswith("widgets[0].children[0]: unknown option 'windw'")]
    assert "(did you mean 'window'?)" in errors[0]


def test_source_params_are_checked_against_the_type():
    errors = errors_of({
        "sources": {
            "web": {"type": "http_json", "params": {"urll": "http://x"}},
            "n": {"type": "network", "params": {"interfce": "eth0"}},
        },
        "widgets": [],
    })
    text = "\n".join(errors)
    assert "sources.web.params: unknown parameter 'urll' (did you mean 'url'?)" in text
    assert "sources.web.params: missing required parameter 'url'" in text
    assert "sources.n.params: unknown parameter 'interfce' (did you mean 'interface'?)" in text


def test_script_arguments_outside_params_are_pointed_to_params():
    errors = errors_of({"sources": {"n": {"type": "network", "interface": "eth0"}}, "widgets": []})
    assert "script arguments go under params" in errors[0]


def test_widget_key_must_refer_to_a_configured_source():
    errors = errors_of({
        "sources": {"cpu": "cpu"},
        "widgets": [
            {"type": "value", "source": "cpuu.total"},
            {"type": "text", "text": "load {cpu.load1:.2f} on {host.name}"},
        ],
    })
    assert "widgets[0]: key 'cpuu.total' refers to source 'cpuu'" in errors[0]
    assert "(did you mean 'cpu'?)" in errors[0]
    assert "widgets[1]: key 'host.name' refers to source 'host'" in errors[1]
    assert len(errors) == 2


def test_bad_widget_option_values_are_config_errors():
    errors = errors_of({
        "sources": {"cpu": "cpu"},
        "widgets": [
            {"type": "graph", "source": "cpu.total", "window": "soon"},
            {"type": "gauge", "source": "cpu.total", "min": 10, "max": 5},
            {"type": "value", "source": "cpu.total", "thresholds": [{"over": 80}]},
            {"type": "graph"},
        ],
    })
    assert "widgets[0]: not a duration: 'soon'" in errors[0]
    assert "widgets[1]: 'min' and 'max' must be numbers with max > min" in errors[1]
    assert "widgets[2]: thresholds[0]: needs exactly one of 'above' or 'below'" in errors[2]
    assert "widgets[3]: needs 'source' or 'series'" in errors[3]


def test_children_cannot_be_positioned_individually():
    errors = errors_of({"widgets": [{"type": "column", "children": [{"type": "clock", "anchor": "top"}]}]})
    assert "widgets[0].children[0].anchor: only top-level items are positioned" in errors[0]


def test_container_needs_children():
    errors = errors_of({"widgets": [{"type": "row"}]})
    assert "widgets[0].children: a row needs a list of items" in errors[0]


def test_yaml_syntax_error_and_missing_file_are_config_errors(write, tmp_path):
    path = write("bad.yaml", "sources: [unclosed\n")
    with pytest.raises(ConfigError, match="YAML syntax error"):
        load_config(path)
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "missing.yaml")


def test_relative_plugin_dirs_resolve_next_to_the_config_file(write, tmp_path):
    path = write("conf/dashboard.yaml", "plugins: [plugins, /abs/dir]\n")
    config = load_config(path)
    assert config.plugin_dirs == [tmp_path / "conf" / "plugins", type(tmp_path)("/abs/dir")]


def test_theme_settings_are_applied():
    config = parse_config({"theme": {"font": "Inter 12", "accent": "#ff0000", "panel": "none", "shadow": False}})
    assert config.theme.font_family == "Inter"
    assert config.theme.font_size == 16.0                 # 12 pt at 96 dpi
    assert config.theme.accent == (1.0, 0.0, 0.0, 1.0)
    assert config.theme.panel is None
    assert config.theme.shadow is False


def test_history_seconds_reach_the_store(registry):
    config = parse_config({
        "history": "2m",
        "sources": {"cpu": "cpu"},
        "widgets": [{"type": "graph", "source": "cpu.total", "window": "1h"}],
    })
    dashboard = Dashboard(config, registry)
    assert dashboard.store.default_retention == 120
    assert dashboard.store._retention["cpu.total"] >= 3600
