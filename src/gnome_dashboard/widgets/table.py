"""Rows of text and numbers, e.g. top processes or query results."""

from __future__ import annotations

from ..draw import Painter
from ..util import format_value, is_number
from .base import Widget


class Table(Widget):
    """Shows a list of rows (mappings or lists) published under one key.

    ``columns`` picks and formats fields: ``[{key: name}, {key: cpu, title: "CPU",
    format: "{:.0f} %"}]``. Without it, the fields of the first row are used.
    """

    default_size = (300.0, 150.0)
    defaults = {
        "source": None,
        "columns": None,
        "header": True,
        "max_rows": None,
    }

    def setup(self):
        if not isinstance(self.opts["source"], str):
            raise ValueError("needs 'source'")
        columns = self.opts["columns"]
        self.columns = None
        if columns is not None:
            if not isinstance(columns, list) or not columns:
                raise ValueError("columns: expected a list")
            self.columns = []
            for index, column in enumerate(columns):
                if isinstance(column, (str, int)):
                    column = {"key": column}
                if not isinstance(column, dict) or "key" not in column:
                    raise ValueError(f"columns[{index}]: expected a field name or a mapping with 'key'")
                unknown = set(column) - {"key", "title", "format", "align"}
                if unknown:
                    raise ValueError(f"columns[{index}]: unknown key {sorted(unknown)[0]!r}")
                self.columns.append(column)

    @staticmethod
    def _cell(row, key):
        if isinstance(row, dict):
            return row.get(key)
        if isinstance(row, (list, tuple)):
            try:
                return row[int(key)]
            except (ValueError, IndexError):
                return None
        return row if key in (0, "0", "value") else None

    def draw(self, ctx, width, height, data, theme):
        p = Painter(ctx, theme)
        top = self.header(p, width)
        rows = data.latest(self.opts["source"])
        if not isinstance(rows, (list, tuple)) or not rows:
            p.text("no rows" if rows is not None else "waiting for data", 0, top,
                   size=theme.small, color=theme.muted)
            return
        columns = self.columns
        if columns is None:
            first = rows[0]
            if isinstance(first, dict):
                columns = [{"key": key} for key in first]
            elif isinstance(first, (list, tuple)):
                columns = [{"key": index} for index in range(len(first))]
            else:
                columns = [{"key": 0}]

        size = theme.small
        pitch = p.line_height(size) + 5
        show_header = bool(self.opts["header"])
        body_top = top + (pitch + 3 if show_header else 0)
        capacity = max(0, int((height - body_top) // pitch))
        if self.opts["max_rows"]:
            capacity = min(capacity, int(self.opts["max_rows"]))
        rows = list(rows[:capacity])

        cells = [[self._cell(row, column["key"]) for column in columns] for row in rows]
        texts = [[format_value(cell, column.get("format")) for cell, column in zip(line, columns)]
                 for line in cells]
        # Numbers align right so their digits line up; text aligns left.
        aligns = [
            column.get("align") or ("right" if any(is_number(line[i]) for line in cells) else "left")
            for i, column in enumerate(columns)
        ]
        titles = [str(column.get("title", column["key"])) for column in columns]
        gap = 12.0
        widths = []
        for i in range(len(columns)):
            content = [p.measure(line[i], size, tabular=True)[0] for line in texts]
            if show_header:
                content.append(p.measure(titles[i], size, "medium")[0])
            widths.append(max(content, default=0))
        # The first column absorbs whatever space is left (or gives some up).
        fixed = sum(widths[1:]) + gap * (len(columns) - 1)
        widths[0] = max(30.0, width - fixed)

        def draw_row(values, y, **style):
            x = 0.0
            for i, text in enumerate(values):
                anchor = x + widths[i] if aligns[i] == "right" else x
                p.text(text, anchor, y, size=size, align=aligns[i], max_width=widths[i], **style)
                x += widths[i] + gap

        if show_header:
            draw_row(titles, top, color=theme.muted, weight="medium")
            p.hline(0, width, top + pitch, theme.axis)
        for index, line in enumerate(texts):
            draw_row(line, body_top + pitch * index, tabular=True)
