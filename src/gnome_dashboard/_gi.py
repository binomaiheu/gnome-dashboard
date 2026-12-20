"""Loads the GObject libraries used for drawing (Pango text on a Cairo context).

PyGObject needs its Cairo bridge (Ubuntu/Debian package ``python3-gi-cairo``)
to pass a Cairo context between Python and GTK/Pango. If the system package is
missing, a copy unpacked into ``<venv>/lib/gi-cairo`` is used instead; see
``scripts/vendor-gi-cairo.sh``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import gi

LOCAL_BRIDGE = Path(sys.prefix) / "lib" / "gi-cairo"


def _require_cairo_bridge() -> None:
    try:
        gi.require_foreign("cairo")
        return
    except ImportError:
        pass
    if LOCAL_BRIDGE.is_dir() and str(LOCAL_BRIDGE) not in gi.__path__:
        gi.__path__.append(str(LOCAL_BRIDGE))
        try:
            gi.require_foreign("cairo")
            return
        except ImportError:
            pass
    raise ImportError(
        "PyGObject's Cairo bridge is missing. Install it with\n"
        "    sudo apt install python3-gi-cairo\n"
        "or, without root, run scripts/vendor-gi-cairo.sh from the project directory."
    )


_require_cairo_bridge()
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")

from gi.repository import GLib, Gio, Pango, PangoCairo  # noqa: E402

__all__ = ["GLib", "Gio", "Pango", "PangoCairo", "gi"]
