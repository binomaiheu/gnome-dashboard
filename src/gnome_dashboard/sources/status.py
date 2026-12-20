"""Up/down checks for web endpoints, TCP services, hosts and systemd units.

Each check takes one target, or ``targets: {name: target}`` to watch several
with one source; fields are then ``<name>.up``, ``<name>.latency_ms``, ...
"""

from __future__ import annotations

import re
import socket
import subprocess
import time
import urllib.error
import urllib.request

from .base import Source
from ..util import sanitize_key
from .web import USER_AGENT


class _Check(Source):
    """Runs ``check(target)`` for one target or each of ``targets``."""

    interval = 60.0
    single: str = "target"  # the parameter naming a single target

    def check(self, target) -> dict:
        raise NotImplementedError

    def setup(self):
        if not self.params.get(self.single) and not self.params.get("targets"):
            raise ValueError(f"needs '{self.single}' or 'targets'")

    def _guarded(self, target) -> dict:
        try:
            return self.check(target)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            return {"up": False, "latency_ms": None, "error": str(exc)}

    def poll(self):
        targets = self.params.get("targets")
        if targets:
            if not isinstance(targets, dict):
                targets = {str(target): target for target in targets}
            return {sanitize_key(name): self._guarded(target) for name, target in targets.items()}
        return self._guarded(self.params[self.single])


class HttpCheck(_Check):
    """Is a URL answering? Fields: up, status, latency_ms."""

    single = "url"
    defaults = {"url": None, "targets": None, "timeout": 5, "max_status": 399}

    def check(self, target):
        request = urllib.request.Request(target, headers={"User-Agent": USER_AGENT})
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=float(self.params["timeout"])) as response:
                status = response.status
        except urllib.error.HTTPError as exc:
            status = exc.code
        latency = (time.monotonic() - started) * 1000
        return {"up": status <= int(self.params["max_status"]), "status": status, "latency_ms": latency}


class TcpCheck(_Check):
    """Does a TCP port accept connections? Target is ``host:port``. Fields: up, latency_ms."""

    single = "address"
    defaults = {"address": None, "targets": None, "timeout": 3}

    def check(self, target):
        host, _, port = str(target).rpartition(":")
        if not host or not port.isdigit():
            raise ValueError(f"address must be host:port, got {target!r}")
        started = time.monotonic()
        with socket.create_connection((host.strip("[]"), int(port)), timeout=float(self.params["timeout"])):
            pass
        return {"up": True, "latency_ms": (time.monotonic() - started) * 1000}


class Ping(_Check):
    """Does a host answer ping? Fields: up, latency_ms."""

    single = "host"
    defaults = {"host": None, "targets": None, "timeout": 2}

    def check(self, target):
        timeout = max(1, int(float(self.params["timeout"])))
        result = subprocess.run(
            ["ping", "-n", "-c", "1", "-W", str(timeout), str(target)],
            capture_output=True, text=True, timeout=timeout + 3,
        )
        match = re.search(r"time[=<]([\d.]+) ?ms", result.stdout)
        values = {"up": result.returncode == 0}
        if match and values["up"]:
            values["latency_ms"] = float(match.group(1))
        return values


class SystemdUnit(_Check):
    """Is a systemd unit active? Fields: up, state. Set ``user: true`` for user units."""

    single = "unit"
    defaults = {"unit": None, "targets": None, "user": False}

    def check(self, target):
        command = ["systemctl"] + (["--user"] if self.params["user"] else []) + ["is-active", str(target)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        state = result.stdout.strip() or "unknown"
        return {"up": state == "active", "state": state}
