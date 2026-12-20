"""gnome-dashboard: monitoring widgets on the GNOME desktop.

What a plugin script imports::

    from gnome_dashboard import source, Source, REQUIRED     # data
    from gnome_dashboard import widget, Widget, Painter      # drawing

The drawing names are resolved on first use, so a script that only collects
data never loads the graphics libraries.
"""

from .sources.base import REQUIRED, Source, source

__version__ = "0.1.0"

__all__ = ["REQUIRED", "Source", "source", "Widget", "widget", "DataView", "Painter"]

_LAZY = {"Widget": "widgets.base", "widget": "widgets.base", "DataView": "widgets.base", "Painter": "draw"}


def __getattr__(name):
    if name in _LAZY:
        import importlib

        value = getattr(importlib.import_module(f"{__name__}.{_LAZY[name]}"), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
