"""Built-in widget types."""

from .bar import Bar, Progress
from .base import DataView, Widget, widget
from .gauge import Gauge
from .graph import Graph
from .heatmap import Heatmap
from .status import Status
from .table import Table
from .text import Clock, Text
from .value import Value

BUILTIN = [Text, Value, Graph, Gauge, Bar, Progress, Status, Table, Heatmap, Clock]

__all__ = ["BUILTIN", "DataView", "Widget", "widget"]
