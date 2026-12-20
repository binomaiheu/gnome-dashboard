"""Values from HTTP APIs, shell commands and files."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request

from .base import REQUIRED, Source
from ..util import dig

USER_AGENT = "gnome-dashboard"


def parse_output(text: str, mode: str = "auto"):
    """Interpret text from a command or file.

    ``number`` -> {value}; ``json`` -> the decoded object; ``lines`` -> {lines,
    count}; ``text`` -> {text}; ``auto`` tries JSON, then a number, then text.
    """
    stripped = text.strip()
    if mode in ("auto", "json"):
        try:
            decoded = json.loads(stripped)
        except ValueError:
            if mode == "json":
                raise ValueError(f"not JSON: {stripped[:60]!r}") from None
        else:
            # A bare JSON number or string is still published under a field name.
            if isinstance(decoded, dict):
                return decoded
            return {"text": decoded} if isinstance(decoded, str) else {"value": decoded}
    if mode in ("auto", "number"):
        try:
            return {"value": float(stripped.split()[0].replace(",", "."))}
        except (ValueError, IndexError):
            if mode == "number":
                raise ValueError(f"not a number: {stripped[:60]!r}") from None
    if mode == "lines":
        lines = [line for line in stripped.splitlines() if line.strip()]
        return {"lines": lines, "count": len(lines)}
    return {"text": stripped}


def fetch_json(url: str, headers: dict | None = None, timeout: float = 10.0):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class HttpJson(Source):
    """Fetches a JSON document and picks values out of it.

    ``fields`` maps a field name to a dotted path in the document
    (``main.temp``, ``items.0.price``). Without ``fields`` the whole document
    is published. ``series`` loads history in one go, from a list of rows or
    from two parallel lists::

        series:
          level: {rows: "data.0.points", time: "0", value: "1"}
          temp:  {time: "hourly.time", value: "hourly.temperature_2m"}
    """

    interval = 300.0
    defaults = {"url": REQUIRED, "fields": None, "series": None, "headers": None, "timeout": 10}

    def poll(self):
        document = fetch_json(self.params["url"], self.params["headers"], float(self.params["timeout"]))
        for name, spec in (self.params["series"] or {}).items():
            if "rows" in spec:
                rows = dig(document, spec["rows"])
                points = [(dig(row, str(spec.get("time", 0))), dig(row, str(spec.get("value", 1)))) for row in rows]
            else:
                points = list(zip(dig(document, spec["time"]), dig(document, spec["value"])))
            self.emit_series(name, [(t, v) for t, v in points if v is not None])
        fields = self.params["fields"]
        if fields:
            return {name: dig(document, path) for name, path in fields.items()}
        if self.params["series"]:
            return None
        return document


class Command(Source):
    """Runs a command and publishes what it prints.

    A number becomes ``value``, a JSON object becomes one field per member,
    anything else becomes ``text``. ``command`` is a string (run by the shell)
    or a list of arguments. Any language can feed the dashboard this way.
    """

    interval = 60.0
    defaults = {"command": REQUIRED, "parse": "auto", "timeout": 30, "cwd": None}

    def poll(self):
        command = self.params["command"]
        cwd = self.params["cwd"]
        result = subprocess.run(
            command, shell=isinstance(command, str), capture_output=True, text=True,
            timeout=float(self.params["timeout"]), cwd=os.path.expanduser(cwd) if cwd else None,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip().splitlines()
            raise RuntimeError(f"exit status {result.returncode}" + (f": {detail[-1]}" if detail else ""))
        return parse_output(result.stdout, self.params["parse"])
