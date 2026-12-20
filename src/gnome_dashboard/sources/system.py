"""Local machine metrics, read with psutil."""

from __future__ import annotations

import os
import time

import psutil

from .base import Source
from ..util import sanitize_key


class Cpu(Source):
    """CPU load. Fields: total (%), cores (list of %), count, freq (MHz), load1/5/15."""

    interval = 2.0
    defaults = {}

    def setup(self):
        psutil.cpu_percent(percpu=True)  # the first reading has no baseline; discard it
        self.wait(0.2)

    def poll(self):
        cores = psutil.cpu_percent(percpu=True)
        values = {
            "total": sum(cores) / len(cores) if cores else 0.0,
            "cores": cores,
            "count": len(cores),
        }
        try:
            frequency = psutil.cpu_freq()
            if frequency:
                values["freq"] = frequency.current
        except (OSError, NotImplementedError):
            pass
        try:
            values["load1"], values["load5"], values["load15"] = os.getloadavg()
        except OSError:
            pass
        return values


class Memory(Source):
    """RAM and swap. Fields: percent, used, available, total, swap_percent, swap_used (bytes)."""

    interval = 5.0
    defaults = {}

    def poll(self):
        memory = psutil.virtual_memory()
        swap = psutil.swap_memory()
        return {
            "percent": memory.percent,
            "used": memory.total - memory.available,
            "available": memory.available,
            "total": memory.total,
            "swap_percent": swap.percent,
            "swap_used": swap.used,
        }


class Disk(Source):
    """Filesystem usage and disk throughput.

    Per path (named after its last directory, ``/`` is ``root``): percent, used,
    free, total. Also read_rate and write_rate in bytes/s across all disks.
    """

    interval = 30.0
    defaults = {"paths": ["/"]}

    def setup(self):
        self._last = None

    def poll(self):
        values = {}
        paths = self.params["paths"]
        for path in [paths] if isinstance(paths, str) else paths:
            usage = psutil.disk_usage(os.path.expanduser(path))
            name = sanitize_key(os.path.basename(os.path.normpath(path)) or "root")
            values[name] = {
                "percent": usage.percent, "used": usage.used, "free": usage.free, "total": usage.total,
            }
        counters = psutil.disk_io_counters()
        now = time.monotonic()
        if counters is not None:
            if self._last is not None:
                elapsed = max(now - self._last[0], 1e-6)
                values["read_rate"] = max(0.0, (counters.read_bytes - self._last[1]) / elapsed)
                values["write_rate"] = max(0.0, (counters.write_bytes - self._last[2]) / elapsed)
            self._last = (now, counters.read_bytes, counters.write_bytes)
        return values


class Network(Source):
    """Network throughput. Fields: rx_rate, tx_rate (bytes/s), rx_total, tx_total (bytes).

    ``interface`` picks one interface; by default all but loopback are summed.
    """

    interval = 2.0
    defaults = {"interface": None}

    def setup(self):
        self._last = None

    def _totals(self):
        interface = self.params["interface"]
        counters = psutil.net_io_counters(pernic=True)
        if interface:
            if interface not in counters:
                raise RuntimeError(f"no interface {interface!r} (have: {', '.join(sorted(counters))})")
            chosen = [counters[interface]]
        else:
            chosen = [c for name, c in counters.items() if name != "lo"]
        return sum(c.bytes_recv for c in chosen), sum(c.bytes_sent for c in chosen)

    def poll(self):
        received, sent = self._totals()
        now = time.monotonic()
        values = {"rx_total": received, "tx_total": sent}
        if self._last is not None:
            elapsed = max(now - self._last[0], 1e-6)
            values["rx_rate"] = max(0.0, (received - self._last[1]) / elapsed)
            values["tx_rate"] = max(0.0, (sent - self._last[2]) / elapsed)
        self._last = (now, received, sent)
        return values


class Sensors(Source):
    """Temperatures in °C and fan speeds in RPM.

    Fields: ``<chip>.<label>`` for every temperature sensor (names lower-cased
    with underscores, e.g. ``coretemp.package_id_0``), ``max`` for the hottest,
    and ``fans.<chip>.<label>``. Run ``gnome-dashboard check --probe`` to see
    the names on this machine.
    """

    interval = 5.0
    defaults = {}

    @staticmethod
    def _collect(readings):
        result = {}
        for chip, entries in readings.items():
            fields = {}
            for index, entry in enumerate(entries):
                name = sanitize_key(entry.label) if entry.label else f"sensor{index}"
                while name in fields:
                    name += "_"
                fields[name] = entry.current
            if fields:
                result[sanitize_key(chip)] = fields
        return result

    def poll(self):
        values = self._collect(psutil.sensors_temperatures())
        readings = [v for chip in values.values() for v in chip.values() if v and v > 0]
        if readings:
            values["max"] = max(readings)
        if hasattr(psutil, "sensors_fans"):
            fans = self._collect(psutil.sensors_fans())
            if fans:
                values["fans"] = fans
        return values


class Battery(Source):
    """Battery state. Fields: present, percent, plugged, seconds_left."""

    interval = 30.0
    defaults = {}

    def poll(self):
        battery = psutil.sensors_battery()
        if battery is None:
            return {"present": False}
        seconds = battery.secsleft if battery.secsleft is not None and battery.secsleft >= 0 else None
        return {
            "present": True,
            "percent": battery.percent,
            "plugged": bool(battery.power_plugged),
            "seconds_left": seconds,
        }


class Processes(Source):
    """The busiest processes. Field: top (rows of name, pid, cpu %, memory %)."""

    interval = 5.0
    defaults = {"count": 5, "sort": "cpu"}

    def setup(self):
        if self.params["sort"] not in ("cpu", "memory"):
            raise ValueError("sort must be 'cpu' or 'memory'")
        self._cores = psutil.cpu_count() or 1
        # psutil measures CPU per process since the previous call; prime it.
        for _ in psutil.process_iter(["cpu_percent"]):
            pass
        self.wait(0.5)

    def poll(self):
        rows = []
        for process in psutil.process_iter(["name", "pid", "cpu_percent", "memory_percent"]):
            info = process.info
            rows.append({
                "name": info["name"] or "?",
                "pid": info["pid"],
                # Share of the whole machine, so it compares with cpu.total.
                "cpu": (info["cpu_percent"] or 0.0) / self._cores,
                "memory": info["memory_percent"] or 0.0,
            })
        rows.sort(key=lambda row: row[self.params["sort"]], reverse=True)
        return {"top": rows[: int(self.params["count"])], "count": len(rows)}
