"""Loads the YAML configuration and reports every problem it can find at once."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .layout import ANCHORS, CONTAINERS, Node
from .theme import Theme, theme_from_config
from .util import parse_duration

DEFAULT_CONFIG = Path("~/.config/gnome-dashboard/dashboard.yaml").expanduser()

_SOURCE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_TOP_KEYS = {"theme", "plugins", "sources", "widgets", "monitor", "scale", "history"}
_SOURCE_KEYS = {"type", "interval", "stale_after", "params"}
_PLACEMENT_KEYS = {"anchor", "offset", "monitor"}
_CONTAINER_KEYS = {"type", "children", "gap", "width", "height", "size", "panel", "padding"} | _PLACEMENT_KEYS


class ConfigError(Exception):
    """One or more problems in the configuration."""

    def __init__(self, errors: list[str] | str, path: Path | None = None):
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        self.path = path
        super().__init__("\n".join(self.errors))


@dataclass
class SourceSpec:
    id: str
    type: str
    interval: float | None = None
    stale_after: float | None = None
    params: dict = field(default_factory=dict)

    @property
    def path(self) -> str:
        return f"sources.{self.id}"


@dataclass
class Config:
    path: Path | None
    theme: Theme
    plugin_dirs: list[Path]
    sources: list[SourceSpec]
    widgets: list[Node]
    monitor: Any = "primary"
    scale: float = 1.0
    history: float = 600.0


def _number(value: Any, where: str, errors: list[str], minimum: float | None = None) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append(f"{where}: expected a number, got {value!r}")
        return None
    if minimum is not None and value < minimum:
        errors.append(f"{where}: must be at least {minimum:g}")
        return None
    return float(value)


def _duration(value: Any, where: str, errors: list[str]) -> float | None:
    try:
        seconds = parse_duration(value)
    except ValueError as exc:
        errors.append(f"{where}: {exc}")
        return None
    if seconds <= 0:
        errors.append(f"{where}: must be positive")
        return None
    return seconds


def _parse_sources(data: Any, errors: list[str]) -> list[SourceSpec]:
    if data is None:
        return []
    if not isinstance(data, dict):
        errors.append("sources: expected a mapping of source id to settings")
        return []
    specs = []
    for source_id, entry in data.items():
        where = f"sources.{source_id}"
        if not isinstance(source_id, str) or not _SOURCE_ID.match(source_id):
            errors.append(f"{where}: a source id may only contain letters, digits, '_' and '-'")
            continue
        if isinstance(entry, str):
            entry = {"type": entry}
        if not isinstance(entry, dict) or not isinstance(entry.get("type"), str):
            errors.append(f"{where}: needs a 'type'")
            continue
        for key in entry:
            if key not in _SOURCE_KEYS:
                errors.append(
                    f"{where}.{key}: unknown setting (use type, interval, stale_after, params; "
                    f"script arguments go under params)"
                )
        spec = SourceSpec(id=source_id, type=entry["type"])
        if entry.get("interval") is not None:
            spec.interval = _duration(entry["interval"], f"{where}.interval", errors)
        if entry.get("stale_after") is not None:
            spec.stale_after = _duration(entry["stale_after"], f"{where}.stale_after", errors)
        params = entry.get("params") or {}
        if not isinstance(params, dict):
            errors.append(f"{where}.params: expected a mapping")
            params = {}
        spec.params = params
        specs.append(spec)
    return specs


def _parse_node(data: Any, where: str, errors: list[str], top_level: bool) -> Node | None:
    if not isinstance(data, dict) or not isinstance(data.get("type"), str):
        errors.append(f"{where}: needs a 'type'")
        return None
    data = dict(data)
    node = Node(type=data.pop("type"), path=where)

    size = data.pop("size", None)
    if size is not None:
        if isinstance(size, (list, tuple)) and len(size) == 2:
            node.width = _number(size[0], f"{where}.size[0]", errors, 1)
            node.height = _number(size[1], f"{where}.size[1]", errors, 1)
        else:
            errors.append(f"{where}.size: expected [width, height]")
    for dimension in ("width", "height"):
        if dimension in data:
            setattr(node, dimension, _number(data.pop(dimension), f"{where}.{dimension}", errors, 1))

    for key in _PLACEMENT_KEYS & set(data):
        if not top_level:
            errors.append(f"{where}.{key}: only top-level items are positioned; children follow their column or row")
            data.pop(key)
    if "anchor" in data:
        anchor = data.pop("anchor")
        if anchor in ANCHORS:
            node.anchor = anchor
        else:
            errors.append(f"{where}.anchor: unknown anchor {anchor!r} (use one of: {', '.join(ANCHORS)})")
    if "offset" in data:
        offset = data.pop("offset")
        if isinstance(offset, (list, tuple)) and len(offset) == 2:
            x = _number(offset[0], f"{where}.offset[0]", errors)
            y = _number(offset[1], f"{where}.offset[1]", errors)
            if x is not None and y is not None:
                node.offset = (x, y)
        else:
            errors.append(f"{where}.offset: expected [x, y]")
    if "monitor" in data:
        node.monitor = data.pop("monitor")

    if node.is_container:
        for key in data:
            if key not in _CONTAINER_KEYS:
                errors.append(f"{where}.{key}: unknown setting for a {node.type}")
        if "gap" in data:
            node.gap = _number(data["gap"], f"{where}.gap", errors, 0) or 0.0
        if data.get("padding") is not None:
            node.padding = _number(data["padding"], f"{where}.padding", errors, 0)
        node.panel = data.get("panel")
        children = data.get("children")
        if not isinstance(children, list) or not children:
            errors.append(f"{where}.children: a {node.type} needs a list of items")
            children = []
        for index, child in enumerate(children):
            parsed = _parse_node(child, f"{where}.children[{index}]", errors, top_level=False)
            if parsed is not None:
                node.children.append(parsed)
    else:
        if "children" in data:
            errors.append(f"{where}.children: only {' and '.join(CONTAINERS)} items have children")
            data.pop("children")
        node.options = data
    return node


def parse_config(data: Any, path: Path | None = None) -> Config:
    """Build a Config from already-decoded YAML. Raises ConfigError listing all problems."""
    errors: list[str] = []
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError("the configuration must be a mapping with 'sources' and 'widgets'", path)
    for key in data:
        if key not in _TOP_KEYS:
            errors.append(f"{key}: unknown top-level setting (known: {', '.join(sorted(_TOP_KEYS))})")

    theme_data = data.get("theme")
    if theme_data is not None and not isinstance(theme_data, dict):
        errors.append("theme: expected a mapping")
        theme_data = None
    theme, theme_errors = theme_from_config(theme_data)
    errors.extend(theme_errors)

    base = path.parent if path is not None else Path.cwd()
    plugin_dirs = []
    plugins = data.get("plugins") or []
    if isinstance(plugins, str):
        plugins = [plugins]
    if not isinstance(plugins, list):
        errors.append("plugins: expected a list of directories")
        plugins = []
    for entry in plugins:
        directory = Path(str(entry)).expanduser()
        plugin_dirs.append(directory if directory.is_absolute() else (base / directory).resolve())

    sources = _parse_sources(data.get("sources"), errors)

    widgets: list[Node] = []
    items = data.get("widgets") or []
    if not isinstance(items, list):
        errors.append("widgets: expected a list")
        items = []
    for index, item in enumerate(items):
        node = _parse_node(item, f"widgets[{index}]", errors, top_level=True)
        if node is not None:
            widgets.append(node)

    scale = 1.0
    if data.get("scale") is not None:
        scale = _number(data["scale"], "scale", errors, 0.25) or 1.0
    history = 600.0
    if data.get("history") is not None:
        history = _duration(data["history"], "history", errors) or 600.0

    if errors:
        raise ConfigError(errors, path)
    return Config(
        path=path, theme=theme, plugin_dirs=plugin_dirs, sources=sources, widgets=widgets,
        monitor=data.get("monitor", "primary"), scale=scale, history=history,
    )


def load_config(path: Path | str) -> Config:
    path = Path(path).expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}", path) from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML syntax error: {exc}", path) from None
    return parse_config(data, path.resolve())
