"""Example plugin: putting an external data acquisition system on the dashboard.

Everything here is SIMULATED so the example runs anywhere. Replace the bodies
with calls to your own system (a serial port, a socket, a vendor library, a
REST API ...) and keep the shape.

Types defined in this file are named after it in YAML (a class name is written
in snake_case, so `Logger` becomes `daq_example.logger`):

    sources:
      station: {type: daq_example.station, interval: 5, params: {name: "Pump house"}}
      logger:  {type: daq_example.logger, params: {rate: 2}}
    widgets:
      - {type: daq_example.tank, source: station.level, max: 3.0}
"""

import math
import random
import time

from gnome_dashboard import Painter, Source, source, widget


# --- 1. A polled source: a plain function ------------------------------------
#
# Called every `interval` seconds in a worker thread. Its keyword arguments are
# the YAML `params`. Return a dict; each entry becomes a key: station.flow, ...


@source(interval=5)
def station(name="demo", noise=0.03):
    """One reading from a (simulated) measuring station."""
    now = time.time()
    flow = 12 + 4 * math.sin(now / 90) + random.gauss(0, noise * 12)
    level = 1.8 + 0.6 * math.sin(now / 240)
    return {
        "name": name,
        "flow": flow,              # l/s
        "level": level,            # m
        "pump_running": flow > 10,
    }


# --- 2. A streaming source: a class with run() --------------------------------
#
# For data that arrives on its own schedule. run() owns its thread and calls
# self.emit() whenever there is something new. self.wait() sleeps but returns
# True at once when the dashboard shuts down or reloads.


class Logger(Source):
    """A (simulated) logger that pushes temperature samples as they are taken."""

    defaults = {"rate": 1.0}   # samples per second

    def setup(self):
        self._temperature = 21.0
        self._samples = 0

    def run(self):
        # Optional: load what the logger already has, so graphs start filled.
        now = time.time()
        backlog = []
        for age in range(600, 0, -5):
            self._temperature += random.gauss(0, 0.05)
            backlog.append((now - age, self._temperature))
        self.emit_series("temperature", backlog)

        while not self.wait(1.0 / self.params["rate"]):
            self._temperature += random.gauss(0, 0.05)
            self._samples += 1
            self.emit({"temperature": self._temperature, "samples": self._samples})


# --- 3. A custom widget: a function that draws --------------------------------
#
# `opts` holds the YAML options merged over `defaults`. The widget is redrawn
# whenever a key named by its `source` option changes.


@widget(defaults={"source": None, "max": 3.0, "unit": "m"}, size=(110, 150))
def tank(ctx, width, height, data, opts, theme):
    """A tank that fills with the value of `source`, from 0 to `max`."""
    p = Painter(ctx, theme)
    level = data.number(opts["source"])
    label_height = p.line_height(theme.font_size) + 4
    tank_height = height - label_height
    tank_width = min(width, 56)
    left = (width - tank_width) / 2

    p.rect(left, 0, tank_width, tank_height, theme.track, radius=6)
    if level is not None:
        fraction = max(0.0, min(1.0, level / opts["max"]))
        filled = tank_height * fraction
        p.rect(left, tank_height - filled, tank_width, filled, theme.accent, radius=6,
               corners=(fraction > 0.95, fraction > 0.95, True, True))
    text = "—" if level is None else f"{level:.2f} {opts['unit']}"
    p.text(text, width / 2, height, weight="semibold", align="center", valign="bottom")
