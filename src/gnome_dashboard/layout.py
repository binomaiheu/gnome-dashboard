"""Turns the widget tree from the YAML into rectangles on a screen.

Top-level items are pinned to an edge or corner of the screen with ``anchor``
and ``offset``. ``column`` and ``row`` items stack their children so that only
the group needs a position.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

ANCHORS = (
    "top-left", "top", "top-right",
    "left", "center", "right",
    "bottom-left", "bottom", "bottom-right",
)
CONTAINERS = ("column", "row")


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    def intersects(self, other: "Rect") -> bool:
        return (
            self.x < other.x + other.w and other.x < self.x + self.w
            and self.y < other.y + other.h and other.y < self.y + self.h
        )


@dataclass
class Node:
    """One item of the ``widgets:`` tree: a widget, or a column/row of items."""

    type: str
    path: str                             # where it is in the YAML, for error messages
    width: float | None = None
    height: float | None = None
    options: dict = field(default_factory=dict)
    children: list["Node"] = field(default_factory=list)
    gap: float = 10.0
    padding: float | None = None
    panel: Any = None                     # containers only: a shared panel behind the group
    anchor: str = "top-left"              # top-level items only
    offset: tuple[float, float] = (20.0, 20.0)
    monitor: Any = None
    widget: Any = None                    # the Widget instance, set by the dashboard

    @property
    def is_container(self) -> bool:
        return self.type in CONTAINERS

    def leaves(self):
        if self.is_container:
            for child in self.children:
                yield from child.leaves()
        else:
            yield self


@dataclass
class Placement:
    node: Node
    rect: Rect
    in_panel: bool = False    # sits inside a container that draws the panel


SizeOf = Callable[[Node], tuple[float, float]]


def _inner_padding(node: Node, default_padding: float) -> float:
    if node.padding is not None:
        return node.padding
    return default_padding if node.panel else 0.0


def _measure(node: Node, avail_w, avail_h, default_size: SizeOf, default_padding: float, sizes: dict):
    if not node.is_container:
        default_w, default_h = default_size(node)
        w = node.width if node.width is not None else (avail_w if avail_w is not None else default_w)
        h = node.height if node.height is not None else (avail_h if avail_h is not None else default_h)
        sizes[id(node)] = (w, h)
        return w, h

    pad = _inner_padding(node, default_padding)
    gaps = node.gap * max(len(node.children) - 1, 0)

    def measure_children(child_w, child_h):
        return [_measure(c, child_w, child_h, default_size, default_padding, sizes) for c in node.children]

    if node.type == "column":
        own_w = node.width if node.width is not None else avail_w
        inner_w = own_w - 2 * pad if own_w is not None else None
        if inner_w is None:
            # No width given anywhere: take the widest child, then give all that width.
            inner_w = max((w for w, _ in measure_children(None, None)), default=0.0)
        measured = measure_children(inner_w, None)
        w = inner_w + 2 * pad
        h = node.height if node.height is not None else sum(h for _, h in measured) + gaps + 2 * pad
    else:  # row
        own_h = node.height if node.height is not None else avail_h
        inner_h = own_h - 2 * pad if own_h is not None else None
        if inner_h is None:
            inner_h = max((h for _, h in measure_children(None, None)), default=0.0)
        own_w = node.width if node.width is not None else avail_w
        if own_w is not None:
            # A row with a known width shares what is left among children without one.
            fixed = [c for c in node.children if c.width is not None]
            flexible = [c for c in node.children if c.width is None]
            used = sum(_measure(c, None, inner_h, default_size, default_padding, sizes)[0] for c in fixed)
            share = (own_w - 2 * pad - gaps - used) / len(flexible) if flexible else 0.0
            for child in node.children:
                _measure(child, max(share, 1.0) if child.width is None else None, inner_h,
                         default_size, default_padding, sizes)
            w = own_w
        else:
            measured = measure_children(None, inner_h)
            w = sum(w for w, _ in measured) + gaps + 2 * pad
        h = inner_h + 2 * pad
    sizes[id(node)] = (w, h)
    return w, h


def _arrange(node: Node, x, y, default_padding: float, sizes: dict, out: list, in_panel: bool):
    w, h = sizes[id(node)]
    out.append(Placement(node, Rect(x, y, w, h), in_panel))
    if not node.is_container:
        return
    pad = _inner_padding(node, default_padding)
    inside = in_panel or bool(node.panel)
    cursor_x, cursor_y = x + pad, y + pad
    for child in node.children:
        child_w, child_h = sizes[id(child)]
        _arrange(child, cursor_x, cursor_y, default_padding, sizes, out, inside)
        if node.type == "column":
            cursor_y += child_h + node.gap
        else:
            cursor_x += child_w + node.gap


def anchor_rect(anchor: str, offset: tuple[float, float], w: float, h: float, area: Rect) -> Rect:
    """Position a w x h box in ``area``. The offset moves it inwards from the
    anchored edges; for centred axes it is a shift from the centre."""
    dx, dy = offset
    if "left" in anchor:
        x = area.x + dx
    elif "right" in anchor:
        x = area.x + area.w - w - dx
    else:
        x = area.x + (area.w - w) / 2 + dx
    if "top" in anchor:
        y = area.y + dy
    elif "bottom" in anchor:
        y = area.y + area.h - h - dy
    else:
        y = area.y + (area.h - h) / 2 + dy
    return Rect(round(x), round(y), round(w), round(h))


def place(node: Node, area: Rect, default_size: SizeOf, default_padding: float = 12.0) -> list[Placement]:
    """Lay out one top-level item (and everything in it) within ``area``.
    Containers come before their children in the result."""
    sizes: dict = {}
    w, h = _measure(node, None, None, default_size, default_padding, sizes)
    origin = anchor_rect(node.anchor, node.offset, w, h, area)
    placements: list[Placement] = []
    _arrange(node, origin.x, origin.y, default_padding, sizes, placements, False)
    return [
        Placement(p.node, Rect(round(p.rect.x), round(p.rect.y), round(p.rect.w), round(p.rect.h)), p.in_panel)
        for p in placements
    ]
