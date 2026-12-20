"""Drawing helpers for widgets: text via Pango, shapes via Cairo.

Widgets get a plain Cairo context and never touch GTK, so the same drawing code
serves the desktop window and offscreen PNG rendering.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

import cairo

from ._gi import Pango, PangoCairo
from .theme import RGBA, Theme

_WEIGHTS = {
    "normal": Pango.Weight.NORMAL,
    "medium": Pango.Weight.MEDIUM,
    "semibold": Pango.Weight.SEMIBOLD,
    "bold": Pango.Weight.BOLD,
}
_ALIGN = {
    "left": Pango.Alignment.LEFT,
    "center": Pango.Alignment.CENTER,
    "right": Pango.Alignment.RIGHT,
}

_font_options = cairo.FontOptions()
_font_options.set_antialias(cairo.ANTIALIAS_GRAY)  # subpixel fringes show on transparency
_font_options.set_hint_style(cairo.HINT_STYLE_SLIGHT)

_tabular = Pango.AttrList()
_tabular.insert(Pango.attr_font_features_new("tnum=1"))


class Painter:
    """A Cairo context plus the theme, with the handful of primitives widgets need."""

    def __init__(self, ctx: cairo.Context, theme: Theme):
        self.ctx = ctx
        self.theme = theme

    # ------------------------------------------------------------------ text

    def _layout(self, text, size, weight, tabular, max_width, wrap, max_height, align):
        layout = PangoCairo.create_layout(self.ctx)
        PangoCairo.context_set_font_options(layout.get_context(), _font_options)
        description = Pango.FontDescription()
        description.set_family(self.theme.font_family)
        description.set_absolute_size((size or self.theme.font_size) * Pango.SCALE)
        description.set_weight(_WEIGHTS.get(weight, Pango.Weight.NORMAL))
        layout.set_font_description(description)
        if tabular:
            layout.set_attributes(_tabular)
        if max_width is not None:
            layout.set_width(int(max(max_width, 1) * Pango.SCALE))
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            if wrap:
                layout.set_wrap(Pango.WrapMode.WORD_CHAR)
                layout.set_alignment(_ALIGN.get(align, Pango.Alignment.LEFT))
                if max_height is not None:
                    layout.set_height(int(max(max_height, 1) * Pango.SCALE))
                else:
                    layout.set_ellipsize(Pango.EllipsizeMode.NONE)
        layout.set_text(str(text), -1)
        return layout

    def measure(self, text, size=None, weight="normal", tabular=False, max_width=None, wrap=False):
        """Width and height in pixels of ``text`` as ``text()`` would draw it."""
        layout = self._layout(text, size, weight, tabular, max_width, wrap, None, "left")
        return layout.get_pixel_size()

    def text(
        self,
        text,
        x: float,
        y: float,
        *,
        size: float | None = None,
        color: RGBA | None = None,
        weight: str = "normal",
        align: str = "left",
        valign: str = "top",
        max_width: float | None = None,
        tabular: bool = False,
        wrap: bool = False,
        max_height: float | None = None,
    ) -> tuple[float, float]:
        """Draw text anchored at (x, y). ``align`` and ``valign`` say which point of
        the text sits on the anchor. With ``wrap``, x is the left edge of a box
        ``max_width`` wide. Text longer than ``max_width`` is ellipsized.
        Returns the drawn (width, height)."""
        layout = self._layout(text, size, weight, tabular, max_width, wrap, max_height, align)
        width, height = layout.get_pixel_size()
        if wrap and max_width is not None:
            left = x
        elif align == "right":
            left = x - width
        elif align == "center":
            left = x - width / 2
        else:
            left = x
        if valign == "middle":
            top = y - height / 2
        elif valign == "bottom":
            top = y - height
        elif valign == "baseline":
            top = y - layout.get_baseline() / Pango.SCALE
        else:
            top = y
        left, top = round(left), round(top)
        color = color or self.theme.color
        ctx = self.ctx
        if self.theme.shadow:
            ctx.set_source_rgba(0, 0, 0, 0.55 * color[3])
            ctx.move_to(left, top + 1)
            PangoCairo.show_layout(ctx, layout)
        ctx.set_source_rgba(*color)
        ctx.move_to(left, top)
        PangoCairo.show_layout(ctx, layout)
        ctx.new_path()
        return width, height

    def line_height(self, size: float | None = None) -> float:
        return self.measure("Ag0", size)[1]

    # ------------------------------------------------------------------ shapes

    def color(self, rgba: RGBA, alpha: float = 1.0) -> None:
        self.ctx.set_source_rgba(rgba[0], rgba[1], rgba[2], rgba[3] * alpha)

    def rounded_path(self, x, y, w, h, radius, corners: Sequence[bool] = (True, True, True, True)):
        """Path for a rectangle with selected corners rounded (tl, tr, br, bl)."""
        ctx = self.ctx
        r = max(0.0, min(radius, w / 2, h / 2))
        tl, tr, br, bl = (r if c else 0.0 for c in corners)
        ctx.new_sub_path()
        ctx.arc(x + w - tr, y + tr, tr, -math.pi / 2, 0)
        ctx.arc(x + w - br, y + h - br, br, 0, math.pi / 2)
        ctx.arc(x + bl, y + h - bl, bl, math.pi / 2, math.pi)
        ctx.arc(x + tl, y + tl, tl, math.pi, 3 * math.pi / 2)
        ctx.close_path()

    def rect(self, x, y, w, h, color: RGBA, radius: float = 0.0, corners=(True, True, True, True)):
        if w <= 0 or h <= 0:
            return
        self.rounded_path(x, y, w, h, radius, corners)
        self.color(color)
        self.ctx.fill()

    def hline(self, x0, x1, y, color: RGBA, width: float = 1.0, dash: Sequence[float] | None = None):
        ctx = self.ctx
        offset = 0.5 if width % 2 else 0.0  # keep hairlines on the pixel grid
        y = round(y) + offset
        ctx.set_line_width(width)
        ctx.set_dash(list(dash) if dash else [])
        self.color(color)
        ctx.move_to(x0, y)
        ctx.line_to(x1, y)
        ctx.stroke()
        ctx.set_dash([])

    def polyline(self, points: Iterable[tuple[float, float]], color: RGBA, width: float = 2.0):
        ctx = self.ctx
        started = False
        for x, y in points:
            if started:
                ctx.line_to(x, y)
            else:
                ctx.move_to(x, y)
                started = True
        if not started:
            return
        ctx.set_line_width(width)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        self.color(color)
        ctx.stroke()

    def dot(self, x, y, radius: float, color: RGBA, ring: RGBA | None = None, ring_width: float = 2.0):
        """A filled marker, optionally separated from what is behind it by a ring."""
        ctx = self.ctx
        if ring is not None:
            ctx.arc(x, y, radius + ring_width, 0, 2 * math.pi)
            self.color(ring)
            ctx.fill()
        ctx.arc(x, y, radius, 0, 2 * math.pi)
        self.color(color)
        ctx.fill()

    def ring(self, x, y, radius: float, color: RGBA, width: float = 2.0):
        ctx = self.ctx
        ctx.arc(x, y, radius, 0, 2 * math.pi)
        ctx.set_line_width(width)
        self.color(color)
        ctx.stroke()

    def arc(self, x, y, radius, start, end, color: RGBA, width: float):
        ctx = self.ctx
        ctx.new_sub_path()
        ctx.arc(x, y, radius, start, end)
        ctx.set_line_width(width)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        self.color(color)
        ctx.stroke()

    def meter(self, x, y, w, h, fraction: float, color: RGBA):
        """A thin progress track: the unfilled part is a faint step of the fill colour."""
        self.rect(x, y, w, h, (color[0], color[1], color[2], color[3] * 0.24), radius=h / 2)
        fraction = max(0.0, min(1.0, fraction))
        if fraction > 0:
            self.rect(x, y, max(h, w * fraction), h, color, radius=h / 2)


def nice_ticks(low: float, high: float, target: int = 4, binary: bool = False) -> list[float]:
    """Round tick values covering low..high, roughly ``target`` of them.
    ``binary`` rounds to multiples of powers of 1024, for byte quantities."""
    if not (math.isfinite(low) and math.isfinite(high)):
        return [0.0, 1.0]
    if high <= low:
        high = low + (abs(low) or 1.0)
    raw = (high - low) / max(target, 1)
    if binary and raw >= 1:
        magnitude = 1024.0 ** math.floor(math.log(raw, 1024))
        multiples = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1024)
    else:
        magnitude = 10 ** math.floor(math.log10(raw))
        multiples = (1, 2, 2.5, 5, 10)
    for multiple in multiples:
        step = multiple * magnitude
        if raw <= step:
            break
    first = math.floor(low / step) * step
    ticks = []
    value = first
    while value < high + step * 1e-9:
        ticks.append(round(value, 12))
        value += step
    if ticks[-1] < high - step * 1e-9:
        ticks.append(round(value, 12))
    return ticks
