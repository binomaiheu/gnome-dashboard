import sys

import pytest

from gnome_dashboard.config import ConfigError, load_config
from gnome_dashboard.dashboard import Dashboard
from gnome_dashboard.plugins import Registry

PLUGIN = '''
    from gnome_dashboard import REQUIRED, Source, source, widget, Widget
    from helper_for_test import DOUBLE

    @source(interval=7)
    def reading(host, scale=1.0):
        """Reads the thing."""
        return {"flow": DOUBLE * scale}

    @source
    def stream(**anything):
        yield {"n": 1}

    class Logger(Source):
        """Pushes samples."""
        defaults = {"port": REQUIRED}
        def run(self):
            self.emit({"v": 1})

    class _Private(Source):
        def poll(self):
            return {}

    class NotFinished(Source):
        pass

    @widget(defaults={"source": None}, size=(100, 40))
    def lamp(ctx, width, height, data, opts, theme):
        pass

    class Level(Widget):
        defaults = {"source": None}
        def draw(self, ctx, width, height, data, theme):
            pass
'''


@pytest.fixture
def plugin_dir(write, tmp_path):
    write("plugins/helper_for_test.py", "DOUBLE = 2\n")
    write("plugins/my_daq.py", PLUGIN)
    write("plugins/_ignored.py", "raise RuntimeError('files starting with _ are not loaded')\n")
    yield tmp_path / "plugins"
    sys.modules.pop("helper_for_test", None)
    if str(tmp_path / "plugins") in sys.path:
        sys.path.remove(str(tmp_path / "plugins"))


def load(plugin_dir):
    registry = Registry().load_builtins()
    registry.load_plugin_dir(plugin_dir)
    return registry


def test_types_are_named_after_the_file(plugin_dir):
    registry = load(plugin_dir)
    assert registry.errors == []
    mine = sorted(name for name in registry.sources if name.startswith("my_daq."))
    assert mine == ["my_daq.logger", "my_daq.reading", "my_daq.stream"]
    assert sorted(n for n in registry.widgets if n.startswith("my_daq.")) == ["my_daq.lamp", "my_daq.level"]
    # Imported names (Source, Widget, the helper) and private classes are not registered.
    assert "helper_for_test.DOUBLE" not in registry.sources


def test_function_signature_becomes_the_params(plugin_dir):
    registry = load(plugin_dir)
    reading = registry.sources["my_daq.reading"]
    assert reading.interval == 7
    assert reading.check_params({"host": "a"}) == []
    assert reading.check_params({}) == ["missing required parameter 'host'"]
    assert "unknown parameter 'hst' (did you mean 'host'?)" in reading.check_params({"hst": "a"})[0]
    assert reading("id", {"host": "a", "scale": 3}).poll() == {"flow": 6}
    assert registry.sources["my_daq.stream"].check_params({"whatever": 1}) == []   # **kwargs accepts all
    assert registry.sources["my_daq.stream"].is_streaming()


def test_decorated_function_stays_callable(plugin_dir):
    load(plugin_dir)
    module = sys.modules["gnome_dashboard_plugin_my_daq"]
    assert module.reading("host", scale=2) == {"flow": 4}


def test_plugin_types_work_in_a_config(plugin_dir, write):
    path = write("dashboard.yaml", """
        plugins: [plugins]
        sources:
          daq: {type: my_daq.reading, params: {host: 10.0.0.5}}
          log: {type: my_daq.logger, params: {port: /dev/ttyUSB0}}
        widgets:
          - {type: my_daq.lamp, source: daq.flow}
          - {type: my_daq.level, source: log.v}
    """)
    config = load_config(path)
    registry = Registry().load_builtins()
    for directory in config.plugin_dirs:
        registry.load_plugin_dir(directory)
    dashboard = Dashboard(config, registry)
    assert [type(s).type_name() for s in dashboard.sources] == ["reading", "logger"]
    assert [leaf.widget.default_size for leaf in dashboard.leaves()] == [(100.0, 40.0), (260.0, 110.0)]


def test_broken_plugin_is_reported_and_others_still_load(plugin_dir, write):
    write("plugins/broken.py", "def oops(:\n")
    registry = load(plugin_dir)
    assert len(registry.errors) == 1 and "broken.py: SyntaxError" in registry.errors[0]
    assert "my_daq.reading" in registry.sources

    config = load_config(write("dashboard.yaml", """
        plugins: [plugins]
        sources: {x: {type: broken.thing}}
    """))
    with pytest.raises(ConfigError) as caught:
        Dashboard(config, registry)
    assert "'broken.thing' is unavailable because its plugin" in caught.value.errors[0]
    assert "SyntaxError" in caught.value.errors[0]


def test_reloading_a_plugin_picks_up_changes(plugin_dir, write):
    load(plugin_dir)
    write("plugins/my_daq.py", "from gnome_dashboard import source\n\n@source\ndef fresh():\n    return 1\n")
    registry = load(plugin_dir)
    assert sorted(n for n in registry.sources if n.startswith("my_daq.")) == ["my_daq.fresh"]


def test_missing_plugin_dir_is_not_an_error(tmp_path):
    registry = Registry().load_builtins()
    registry.load_plugin_dir(tmp_path / "does-not-exist")
    assert registry.errors == []
    assert tmp_path / "does-not-exist" in registry.plugin_dirs      # still watched, in case it appears
