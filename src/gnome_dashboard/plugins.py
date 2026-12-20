"""Finds source and widget types: the built-in ones and those in plugin files.

A plugin is any ``.py`` file in a plugin directory. Every ``Source`` or
``Widget`` subclass and every ``@source`` / ``@widget`` function defined in it
becomes a type named ``<file name>.<name>``: ``daq`` in ``my_daq.py`` is used
in YAML as ``type: my_daq.daq``.
"""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import logging
import sys
from pathlib import Path

from .sources.base import Source
from .sources import BUILTIN_MODULES
from .widgets import BUILTIN as BUILTIN_WIDGETS
from .widgets.base import Widget

log = logging.getLogger(__name__)

DEFAULT_PLUGIN_DIR = Path("~/.config/gnome-dashboard/plugins").expanduser()


def _types_in(module, base, marker: str):
    """Classes of kind ``base`` defined in ``module`` (not merely imported into it)."""
    found = []
    for name, obj in list(vars(module).items()):
        if inspect.isclass(obj):
            cls = obj  # a Source / Widget subclass
        elif inspect.isfunction(obj):
            cls = getattr(obj, marker, None)  # a function wrapped by @source / @widget
        else:
            continue
        if not inspect.isclass(cls) or not issubclass(cls, base) or cls is base:
            continue
        if cls.__module__ != module.__name__ or name.startswith("_"):
            continue
        if base is Source and not cls.is_concrete():
            continue
        if base is Widget and cls.draw is Widget.draw:
            continue
        found.append(cls)
    return found


class Registry:
    """All known source and widget types, by the name used in YAML."""

    def __init__(self):
        self.sources: dict[str, type[Source]] = {}
        self.widgets: dict[str, type[Widget]] = {}
        self.origin: dict[str, str] = {}
        self.errors: list[str] = []
        self.plugin_dirs: list[Path] = []
        self.plugin_files: list[Path] = []

    def load_builtins(self) -> "Registry":
        for module_name in BUILTIN_MODULES:
            module = importlib.import_module(module_name)
            for cls in _types_in(module, Source, "__gd_source__"):
                self._add(self.sources, cls.type_name(), cls, "built-in")
        for cls in BUILTIN_WIDGETS:
            self._add(self.widgets, cls.type_name(), cls, "built-in")
        return self

    def load_plugin_dir(self, directory: Path) -> None:
        directory = Path(directory).expanduser()
        if directory in self.plugin_dirs:
            return
        self.plugin_dirs.append(directory)
        if not directory.is_dir():
            return
        # Plugins may import helper modules that sit next to them.
        if str(directory) not in sys.path:
            sys.path.insert(0, str(directory))
        for path in sorted(directory.glob("*.py")):
            if not path.name.startswith("_"):
                self.load_plugin_file(path)

    def load_plugin_file(self, path: Path) -> None:
        path = Path(path)
        self.plugin_files.append(path)
        module_name = f"gnome_dashboard_plugin_{path.stem}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
        except Exception as exc:  # a broken plugin must not stop the others
            sys.modules.pop(module_name, None)
            message = f"plugin {path}: {type(exc).__name__}: {exc}"
            log.warning("could not load %s", message, exc_info=True)
            self.errors.append(message)
            return
        for cls in _types_in(module, Source, "__gd_source__"):
            self._add(self.sources, f"{path.stem}.{cls.type_name()}", cls, str(path))
        for cls in _types_in(module, Widget, "__gd_widget__"):
            self._add(self.widgets, f"{path.stem}.{cls.type_name()}", cls, str(path))

    def _add(self, table: dict, name: str, cls: type, origin: str) -> None:
        table[name] = cls
        self.origin[name] = origin

    def failed_plugin(self, type_name: str) -> str | None:
        """The load error for the plugin a type name points at, if it failed."""
        stem = type_name.split(".", 1)[0]
        for error in self.errors:
            if f"/{stem}.py:" in error:
                return error
        return None


def build_registry(plugin_dirs=()) -> Registry:
    registry = Registry().load_builtins()
    for directory in [DEFAULT_PLUGIN_DIR, *plugin_dirs]:
        registry.load_plugin_dir(directory)
    return registry
