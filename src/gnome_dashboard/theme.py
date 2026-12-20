"""Colours, fonts and spacing shared by all widgets.

The defaults are tuned for light text on a dark, translucent panel over a
wallpaper. Series and status colours are a colour-blind-checked set for dark
surfaces; keep their order when overriding only some of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from typing import Any

RGBA = tuple[float, float, float, float]

_HEX = re.compile(r"^#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

# Categorical series colours for dark surfaces, in their fixed assignment order.
SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]

# One-hue ramp for magnitude (heatmaps): dark = low, light = high on a dark surface.
SEQUENTIAL = ["#0e3d7e", "#1757ac", "#2370cd", "#519ced", "#9dc8f7"]


def parse_color(value: Any) -> RGBA:
    """``#rgb``, ``#rgba``, ``#rrggbb`` or ``#rrggbbaa`` to floats in 0..1."""
    if isinstance(value, (tuple, list)) and len(value) in (3, 4):
        parts = [float(v) for v in value]
        return (parts[0], parts[1], parts[2], parts[3] if len(parts) == 4 else 1.0)
    text = str(value).strip()
    if not _HEX.match(text):
        raise ValueError(f"not a colour: {value!r} (use #rgb, #rrggbb or #rrggbbaa)")
    digits = text[1:]
    if len(digits) in (3, 4):
        digits = "".join(c * 2 for c in digits)
    channels = [int(digits[i : i + 2], 16) / 255.0 for i in range(0, len(digits), 2)]
    if len(channels) == 3:
        channels.append(1.0)
    return (channels[0], channels[1], channels[2], channels[3])


def with_alpha(color: RGBA, alpha: float) -> RGBA:
    return (color[0], color[1], color[2], color[3] * alpha)


def mix(a: RGBA, b: RGBA, t: float) -> RGBA:
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(4))  # type: ignore[return-value]


def system_font() -> tuple[str, float]:
    """The desktop's interface font (family, size in points)."""
    try:
        from gi.repository import Gio

        schema = Gio.SettingsSchemaSource.get_default().lookup("org.gnome.desktop.interface", True)
        if schema is not None:
            name = Gio.Settings.new("org.gnome.desktop.interface").get_string("font-name")
            return split_font(name)
    except Exception:
        pass
    return ("Sans", 10.0)


def split_font(description: str) -> tuple[str, float]:
    """``"Ubuntu 10"`` -> ``("Ubuntu", 10.0)``; the size is optional."""
    match = re.match(r"^(.*?)[ ,]+(\d+(?:\.\d+)?)$", description.strip())
    if match:
        return (match.group(1).strip(" ,") or "Sans", float(match.group(2)))
    return (description.strip() or "Sans", 10.0)


@dataclass
class Theme:
    font: str = "system"
    color: RGBA = parse_color("#efefef")
    muted: RGBA = parse_color("#b9b9b9")
    accent: RGBA = parse_color(SERIES[0])
    panel: RGBA | None = parse_color("#19191980")
    surface: RGBA = parse_color("#191919")
    grid: RGBA = parse_color("#ffffff1a")
    axis: RGBA = parse_color("#ffffff38")
    track: RGBA = parse_color("#ffffff1f")
    good: RGBA = parse_color("#0aac23")
    warning: RGBA = parse_color("#fbb315")
    serious: RGBA = parse_color("#f18a59")
    critical: RGBA = parse_color("#dc3c3d")
    palette: list[RGBA] = field(default_factory=lambda: [parse_color(c) for c in SERIES])
    sequential: list[RGBA] = field(default_factory=lambda: [parse_color(c) for c in SEQUENTIAL])
    radius: float = 10.0
    padding: float = 12.0
    shadow: bool = True

    # Filled in from ``font`` by ``__post_init__``.
    font_family: str = field(default="Sans", init=False)
    font_size: float = field(default=13.0, init=False)

    def __post_init__(self):
        family, points = system_font() if self.font == "system" else split_font(self.font)
        self.font_family = family
        self.font_size = round(points * 96.0 / 72.0, 1)  # points to pixels

    # ---- sizes derived from the base font size, in pixels

    @property
    def small(self) -> float:
        return round(self.font_size * 0.85, 1)

    @property
    def large(self) -> float:
        return round(self.font_size * 2.3, 1)

    # ---- colours

    def resolve(self, spec: Any, default: RGBA | None = None) -> RGBA:
        """A colour option from YAML: a hex value, a theme role (``accent``,
        ``warning``, ...) or ``series1`` .. ``series8``."""
        if spec is None:
            return default if default is not None else self.accent
        if isinstance(spec, (tuple, list)):
            return parse_color(spec)
        text = str(spec).strip()
        match = re.match(r"^series(\d+)$", text)
        if match:
            return self.series(int(match.group(1)) - 1)
        if text in _COLOR_ROLES:
            value = getattr(self, text)
            return value if value is not None else (0.0, 0.0, 0.0, 0.0)
        return parse_color(text)

    def series(self, index: int) -> RGBA:
        """Series colours are assigned by position; past the last one they repeat."""
        return self.palette[index % len(self.palette)]

    def status(self, name: str | None) -> RGBA:
        if name in ("good", "warning", "serious", "critical"):
            return getattr(self, name)
        return self.resolve(name)


_COLOR_ROLES = {
    "color", "muted", "accent", "panel", "surface", "grid", "axis", "track",
    "good", "warning", "serious", "critical",
}
_NUMBER_KEYS = {"radius", "padding"}


def theme_from_config(data: dict | None) -> tuple[Theme, list[str]]:
    """Build a theme from the YAML ``theme:`` mapping. Returns (theme, errors)."""
    errors: list[str] = []
    kwargs: dict[str, Any] = {}
    known = {f.name for f in fields(Theme) if f.init}
    for key, value in (data or {}).items():
        if key not in known:
            errors.append(f"theme.{key}: unknown setting (known: {', '.join(sorted(known))})")
            continue
        try:
            if key in _COLOR_ROLES:
                if key == "panel" and value in (None, False, "none"):
                    kwargs[key] = None
                else:
                    kwargs[key] = parse_color(value)
            elif key in ("palette", "sequential"):
                if not isinstance(value, list) or not value:
                    raise ValueError("expected a list of colours")
                kwargs[key] = [parse_color(v) for v in value]
            elif key in _NUMBER_KEYS:
                kwargs[key] = float(value)
            elif key == "shadow":
                kwargs[key] = bool(value)
            else:
                kwargs[key] = str(value)
        except (ValueError, TypeError) as exc:
            errors.append(f"theme.{key}: {exc}")
    return Theme(**kwargs), errors
