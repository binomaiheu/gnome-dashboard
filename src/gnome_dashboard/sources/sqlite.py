"""Values from an SQLite database."""

from __future__ import annotations

import os
import sqlite3

from .base import REQUIRED, Source


class Sqlite(Source):
    """Runs a query against an SQLite file (opened read-only).

    ``mode`` decides how the result is published:

    - ``row`` (default): the first row, one field per column
    - ``rows``: all rows under ``rows`` (for the table and heatmap widgets)
    - ``series``: the first column is a timestamp, every other column becomes a
      field with its full history (for graphs)
    """

    interval = 60.0
    defaults = {"path": REQUIRED, "query": REQUIRED, "mode": "row", "timeout": 5}

    def setup(self):
        if self.params["mode"] not in ("row", "rows", "series"):
            raise ValueError("mode must be row, rows or series")

    def poll(self):
        path = os.path.abspath(os.path.expanduser(str(self.params["path"])))
        if not os.path.exists(path):
            raise FileNotFoundError(f"no database at {path}")
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=float(self.params["timeout"]))
        try:
            cursor = connection.execute(str(self.params["query"]))
            columns = [column[0] for column in cursor.description or []]
            rows = cursor.fetchall()
        finally:
            connection.close()

        mode = self.params["mode"]
        if mode == "rows":
            return {"rows": [dict(zip(columns, row)) for row in rows], "count": len(rows)}
        if mode == "series":
            for index, column in enumerate(columns[1:], start=1):
                self.emit_series(column, [(row[0], row[index]) for row in rows if row[index] is not None])
            return None
        if not rows:
            return None
        return dict(zip(columns, rows[0]))
