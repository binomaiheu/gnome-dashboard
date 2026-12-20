"""Small helpers shared by sources, widgets and the config loader."""

from __future__ import annotations

import datetime as _dt
import math
import re
import string
from typing import Any, Callable

_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(ms|s|m|h|d|w)?\s*$")
_UNIT_SECONDS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, None: 1}

MISSING = "—"


def parse_duration(value: Any) -> float:
    """Turn ``30``, ``"30s"``, ``"5m"``, ``"2h"``, ``"1d"`` into seconds."""
    if isinstance(value, bool):
        raise ValueError(f"not a duration: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    match = _DURATION.match(str(value))
    if not match:
        raise ValueError(f"not a duration: {value!r} (use e.g. 30s, 5m, 2h, 1d)")
    return float(match.group(1)) * _UNIT_SECONDS[match.group(2)]


def short_duration(seconds: float) -> str:
    """Compact label for a time span: ``5m``, ``2h``, ``90s``."""
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size and seconds % size == 0:
            return f"{int(seconds // size)}{unit}"
    return f"{seconds:g}s"


def parse_time(value: Any) -> float:
    """Epoch seconds from a number (s or ms), datetime, date or ISO-8601 string."""
    if isinstance(value, bool):
        raise ValueError(f"not a timestamp: {value!r}")
    if isinstance(value, (int, float)):
        # Anything this large is milliseconds, not seconds (year ~5138 otherwise).
        return float(value) / 1000.0 if abs(value) > 1e11 else float(value)
    if isinstance(value, _dt.datetime):
        return value.timestamp()
    if isinstance(value, _dt.date):
        return _dt.datetime(value.year, value.month, value.day).timestamp()
    text = str(value).strip()
    try:
        return parse_time(float(text))
    except ValueError:
        pass
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return _dt.datetime.fromisoformat(text).timestamp()
    except ValueError:
        raise ValueError(f"not a timestamp: {value!r}") from None


def is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def sanitize_key(name: Any) -> str:
    """Make an arbitrary label usable as one segment of a data key."""
    text = re.sub(r"[^0-9A-Za-z]+", "_", str(name)).strip("_").lower()
    return text or "unnamed"


def snake_case(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def dig(data: Any, path: str) -> Any:
    """Follow a dotted path through nested dicts and lists (``a.b.0.c``)."""
    current = data
    if path in ("", "."):
        return current
    for part in str(path).split("."):
        if isinstance(current, dict):
            if part not in current:
                raise KeyError(f"no field {part!r} while following {path!r}")
            current = current[part]
        elif isinstance(current, (list, tuple)):
            try:
                current = current[int(part)]
            except (ValueError, IndexError):
                raise KeyError(f"bad list index {part!r} while following {path!r}") from None
        else:
            raise KeyError(f"cannot descend into {type(current).__name__} at {part!r} in {path!r}")
    return current


# --------------------------------------------------------------------------- formatting


def human_bytes(value: float, suffix: str = "") -> str:
    value = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(value) < 1024 or unit == "TiB":
            whole = unit == "B" or abs(value) >= 100 or value == int(value)
            digits = 0 if whole else 1
            return f"{value:.{digits}f} {unit}{suffix}"
        value /= 1024
    return f"{value:.1f} TiB{suffix}"


def human_duration(seconds: float) -> str:
    seconds = int(abs(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def compact_number(value: float) -> str:
    value = float(value)
    for limit, unit in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e4, "K")):
        if abs(value) >= limit:
            scaled = value / (limit if unit != "K" else 1e3)
            return f"{scaled:.1f}{unit}".replace(".0", "")
    return auto_number(value)


def auto_number(value: Any) -> str:
    """Readable default for a value when no format was given."""
    if value is None:
        return MISSING
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return f"{value:,d}"
    if isinstance(value, float):
        if not math.isfinite(value):
            return MISSING
        if value == int(value) and abs(value) < 1e15:
            return f"{int(value):,d}"
        magnitude = abs(value)
        if magnitude >= 100:
            return f"{value:,.0f}"
        if magnitude >= 10:
            return f"{value:.1f}"
        return f"{value:.2f}"
    return str(value)


_CUSTOM_SPECS: dict[str, Callable[[float], str]] = {
    "bytes": human_bytes,
    "rate": lambda v: human_bytes(v, "/s"),
    "duration": human_duration,
    "compact": compact_number,
}


class _Formatter(string.Formatter):
    """``str.format`` with dotted data keys, extra specs and tolerant of missing data.

    Extra format specs: ``{:bytes}``, ``{:rate}``, ``{:duration}``, ``{:compact}``.
    Missing values render as an em dash instead of raising.
    """

    def __init__(self, lookup: Callable[[str], Any] | None = None):
        super().__init__()
        self._lookup = lookup

    def get_field(self, field_name, args, kwargs):
        if field_name.isdigit():
            index = int(field_name)
            return (args[index] if index < len(args) else None), field_name
        if self._lookup is None:
            return None, field_name
        return self._lookup(field_name), field_name

    def format_field(self, value, format_spec):
        if value is None:
            return MISSING
        if format_spec in _CUSTOM_SPECS:
            return _CUSTOM_SPECS[format_spec](value) if is_number(value) else str(value)
        if not format_spec:
            return auto_number(value)
        try:
            return format(value, format_spec)
        except (ValueError, TypeError):
            return str(value)


def format_value(value: Any, fmt: str | None = None) -> str:
    """Format one value with a ``str.format`` pattern such as ``"{:.1f} °C"``."""
    if fmt is None:
        return auto_number(value)
    if value is None:
        return MISSING
    try:
        return _Formatter().vformat(fmt, (value,), {})
    except (ValueError, IndexError, KeyError):
        return str(value)


def format_template(template: str, lookup: Callable[[str], Any]) -> str:
    """Fill ``{source.field:spec}`` placeholders in a text template."""
    try:
        return _Formatter(lookup).vformat(template, (), {})
    except (ValueError, IndexError, KeyError) as exc:
        return f"[bad template: {exc}]"


def template_keys(template: str) -> list[str]:
    """Data keys referenced by a template."""
    keys = []
    try:
        for _, field, _, _ in string.Formatter().parse(template):
            if field and not field.isdigit():
                keys.append(field)
    except ValueError:
        pass
    return keys
