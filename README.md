# gnome-dashboard

Monitoring graphs, trackers and values drawn straight onto the GNOME desktop:
transparent, always below your application windows, and click-through, so they
read as part of the wallpaper.

- **Sources** are Python: built-in ones for system metrics, web APIs, service
  checks, MQTT and SQLite, plus your own scripts dropped into a plugin folder.
- **Layout** is one YAML file, reloaded whenever you save it.
- A failing script never takes the dashboard down: its widgets dim, show the
  error, and recover when the script does.

```
sources (Python)  ->  data store (latest value + history per key)  ->  widgets (YAML)  ->  desktop
```

## Requirements

- GNOME on **X11** (see [Limitations](#limitations) for Wayland)
- Python 3.10+ and the system GTK bindings:

  ```bash
  sudo apt install python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0
  ```

## Install

The virtualenv must use the system Python so that it can see those bindings:

```bash
uv venv --python /usr/bin/python3 --system-site-packages
uv pip install -e .              # add ".[mqtt]" for the MQTT source, ".[dev]" for the tests
```

If you cannot install `python3-gi-cairo` system-wide, `scripts/vendor-gi-cairo.sh`
downloads that package and unpacks its one module into the virtualenv, without root.

## Quick start

```bash
gnome-dashboard init                # writes ~/.config/gnome-dashboard/dashboard.yaml
gnome-dashboard run                 # shows it on the desktop
gnome-dashboard autostart enable    # start at login
```

To see everything at once, run the example, which uses every source and widget type:

```bash
gnome-dashboard run -c examples/dashboard.yaml
```

## Commands

| Command | What it does |
|---|---|
| `run [--windowed]` | Show the dashboard. `--windowed` uses a normal window, for trying things out. |
| `check [--probe]` | Validate the configuration. `--probe` also runs the sources for a few seconds and lists every key they publish. |
| `list [NAME]` | List source and widget types, or show the options of one. |
| `render -o FILE` | Draw the dashboard to a PNG (`--size`, `--background COLOUR|PNG|none`). |
| `init` | Write a starter configuration. |
| `autostart enable|disable` | Start at login, or stop doing so. |

All take `-c FILE`; the default is `~/.config/gnome-dashboard/dashboard.yaml`.

## Configuration

```yaml
plugins: [~/monitoring/scripts]      # extra plugin folders (optional)

sources:
  cpu:   {type: cpu, interval: 2}
  daq:   {type: my_daq.reading, interval: 10, params: {host: 10.0.0.5}}

widgets:
  - type: column
    anchor: top-right
    offset: [24, 24]
    width: 320
    panel: true
    children:
      - {type: graph, title: CPU, source: cpu.total, window: 5m, height: 130}
      - {type: value, title: Flow, source: daq.flow, format: "{:.1f}", unit: "l/s", height: 90}
```

### Sources

Each entry under `sources:` has an id and these settings:

| Setting | Meaning |
|---|---|
| `type` | A built-in type, or `<plugin file>.<name>` for your own. |
| `interval` | Time between polls (`2`, `30s`, `5m`, `1h`). Each type has a default. |
| `params` | Arguments for the source. |
| `stale_after` | Dim the widgets when no value arrived for this long. Default: three intervals for polled sources, never for streaming ones. |

Every value a source publishes gets a **key**: `<source id>.<field>`. Nested
values become dotted keys (`temps.coretemp.package_id_0`). To find out which
keys exist on your machine:

```bash
gnome-dashboard check --probe
```

Built-in source types (`gnome-dashboard list NAME` shows the parameters of each):

| Type | Publishes |
|---|---|
| `cpu` | `total`, `cores`, `count`, `freq`, `load1`, `load5`, `load15` |
| `memory` | `percent`, `used`, `available`, `total`, `swap_percent`, `swap_used` |
| `disk` | per path `<name>.percent/used/free/total` (`/` is `root`), `read_rate`, `write_rate` |
| `network` | `rx_rate`, `tx_rate`, `rx_total`, `tx_total` |
| `sensors` | `<chip>.<label>` temperatures, `max`, `fans.<chip>.<label>` |
| `battery` | `present`, `percent`, `plugged`, `seconds_left` |
| `processes` | `top` (rows of name, pid, cpu, memory), `count` |
| `http_json` | fields picked from a JSON API by dotted path; can backfill history |
| `command` | output of any command: a number, JSON, or text |
| `file` | content of a file: a number, JSON, text or lines |
| `http_check`, `tcp_check`, `ping`, `systemd_unit` | `up` plus `latency_ms`, `status` or `state`; one target or several |
| `countdown` | `text`, `days`, `hours`, `seconds`, `done`, `fraction` |
| `mqtt` | one field per subscribed topic, updated as messages arrive |
| `sqlite` | a query result as one row, all rows, or a time series |

### Widgets

Top-level items are pinned to the screen with `anchor` (`top-left`, `top`,
`top-right`, `left`, `center`, `right`, `bottom-left`, `bottom`,
`bottom-right`) and `offset: [x, y]`, the distance in pixels from the anchored
edges. Positions are relative to the area not covered by the top bar and dock.
Sizes are `size: [w, h]`, or `width` / `height`.

`column` and `row` stack their `children`, so only the group needs a position.
They take `gap`, `padding`, and `panel: true` to draw one shared panel behind
the group. A `monitor` setting (`primary`, an index, or a connector name such
as `HDMI-1`) at the top of the file or on a top-level item picks the screen.

| Type | Shows | Main options |
|---|---|---|
| `value` | one number, large | `source`, `format`, `unit`, `sparkline: 10m`, `thresholds` |
| `graph` | values over time | `source` or `series`, `window`, `min`, `max`, `fill`, `format`, `unit`, `reference` |
| `gauge` | a value on an arc | `source`, `min`, `max`, `format`, `unit`, `thresholds` |
| `bar` | meters, one per value | `items` or `source` (a number, list or mapping), `min`, `max`, `format`, `thresholds` |
| `progress` | progress to a target | `source`, `target` (number or key), `min`, `format` |
| `status` | up/down lights | `items` with `source`, `label`, `detail`, `format`; `up_text`, `down_text` |
| `table` | rows | `source`, `columns` with `key`, `title`, `format`, `align`; `max_rows` |
| `heatmap` | a calendar of daily values | `source` (date-to-value mapping or rows), `weeks`, `max` |
| `text` | text with live values | `text: "CPU {cpu.total:.0f} %"` or `source`; `size`, `weight`, `align`, `muted` |
| `clock` | time and date | `format`, `date_format` (strftime), `align` |

Every widget also takes `title`, `color`, `panel` and `padding`.

**Formats** are Python format strings applied to the value: `"{:.1f}"`,
`"{:.0%}"`. Four extra ones handle common units: `{:bytes}` (3.2 GiB),
`{:rate}` (1.5 MiB/s), `{:duration}` (2d 3h) and `{:compact}` (12.9K). Put the
unit in `unit:` rather than in the format when you want graph axes to show
plain numbers.

**Thresholds** attach a status to a range. Later entries win:

```yaml
thresholds:
  - {above: 70, status: warning, label: warm}
  - {above: 90, status: critical, label: hot}
```

`status` is `good`, `warning`, `serious` or `critical`. The label is shown
beside the coloured mark, so the state never depends on colour alone.

**Series** in a graph are keys, or mappings with a label and colour. All
series share one vertical axis; put quantities with different scales in
separate graphs.

```yaml
series:
  - {source: net.rx_rate, label: down}
  - {source: net.tx_rate, label: up, color: series3}
```

### Theme and global settings

```yaml
theme:
  font: "Ubuntu 10"        # default: the desktop's interface font
  color: "#efefef"         # text
  muted: "#b9b9b9"         # labels, axes
  accent: "#338ced"        # single-series colour
  panel: "#19191980"       # background of panels; `none` to draw without
  shadow: true             # soft shadow under text, for busy wallpapers
  radius: 10
  padding: 12
  palette: ["#338ced", "#e76624", "#00a888"]   # series colours, in order

scale: 1.25                # enlarge everything, e.g. on a high-resolution screen
history: 10m               # history kept for keys no graph asks more of
monitor: primary
```

Colours are `#rgb`, `#rrggbb` or `#rrggbbaa`. A widget's `color` may also be a
theme role (`accent`, `warning`, ...) or `series1` to `series8`. The default
series colours are chosen to stay distinguishable with colour-vision
deficiencies; if you replace them, keep neighbouring colours clearly different.

## Writing your own source

Put a `.py` file in `~/.config/gnome-dashboard/plugins/` (or a folder listed
under `plugins:`). Everything it defines is named after the file: `reading` in
`my_daq.py` is `type: my_daq.reading`. See `examples/plugins/` for complete,
commented examples.

**Polled**: a function that returns the current values. It runs in its own
thread every `interval` seconds, so it may block. Its keyword arguments are
the YAML `params`.

```python
from gnome_dashboard import source

@source(interval=10)
def reading(host, port=502):
    flow, level = my_library.read(host, port)
    return {"flow": flow, "level": level}       # keys: <id>.flow, <id>.level
```

**Streaming**: for data that arrives on its own schedule. Either a generator
function, where every `yield` publishes values:

```python
@source
def serial_logger(device="/dev/ttyUSB0"):
    with open(device) as port:
        for line in port:
            yield {"temperature": float(line)}
```

or a class, when you need setup, cleanup or history:

```python
from gnome_dashboard import REQUIRED, Source

class Logger(Source):
    defaults = {"host": REQUIRED, "rate": 1.0}      # accepted params and their defaults

    def setup(self):                                # once, before run()
        self.connection = my_library.connect(self.params["host"])

    def run(self):
        self.emit_series("temperature", self.connection.history())   # [(timestamp, value), ...]
        while not self.wait(1 / self.params["rate"]):                # True when shutting down
            self.emit({"temperature": self.connection.read()})

    def close(self):                                # called from another thread on shutdown
        self.connection.close()                     # use it to unblock run()
```

A class with `poll()` instead of `run()` is a polled source with state. Class
names are written in snake_case in YAML: `Logger` in `my_daq.py` is
`my_daq.logger`.

What you return or emit can be numbers, text, booleans, lists (for tables and
bars) or nested mappings. Numbers are kept as history for graphs. Timestamps
passed to `emit(values, ts)` and `emit_series` may be epoch seconds or
milliseconds, `datetime` objects or ISO-8601 strings.

If a source raises, the error is logged and shown in its widgets, which dim,
and the source is retried with increasing delays (up to 5 minutes). Use
`self.log` for your own messages. Saving a plugin file reloads the dashboard.

## Writing your own widget

A function that draws into a box with [Cairo](https://pycairo.readthedocs.io):

```python
from gnome_dashboard import Painter, widget

@widget(defaults={"source": None, "max": 3.0}, size=(110, 150))
def tank(ctx, width, height, data, opts, theme):
    p = Painter(ctx, theme)
    level = data.number(opts["source"])                   # None until data arrives
    p.rect(0, 0, width, height, theme.track, radius=6)
    if level is not None:
        filled = height * min(level / opts["max"], 1.0)
        p.rect(0, height - filled, width, filled, theme.accent, radius=6)
    p.text(f"{level:.2f} m" if level is not None else "—", width / 2, height / 2,
           align="center", valign="middle", weight="semibold")
```

- `data.latest(key)`, `data.number(key)` and `data.history(key, seconds)` read values.
- `Painter` has `text`, `rect`, `polyline`, `dot`, `arc`, `meter` and `hline`; `ctx` is there for anything else.
- The widget is redrawn when a key named by its `source`, `series` or `items` option changes. Pass `refresh=1` to `@widget` to also redraw on a timer.
- For more control, subclass `Widget` and implement `draw(self, ctx, width, height, data, theme)`; the built-in widgets in `src/gnome_dashboard/widgets/` are written that way.

## Troubleshooting

- **A widget shows `—`**: no value for that key yet. `gnome-dashboard check --probe` lists the keys each source really publishes.
- **A widget is dim with a message under it**: its source is failing; the message is the error. Run `gnome-dashboard run -v` in a terminal for the full traceback.
- **A message in the bottom-left corner**: the last save could not be loaded, and the previous configuration is still running. Fix the problem it names and save again.
- **Trying a layout**: `gnome-dashboard run --windowed`, or `render -o preview.png --background ~/wallpaper.png`.

## Limitations

- **X11 only for now.** On Wayland, GNOME does not let an application place itself in the desktop layer, so the dashboard falls back to a normal window. The window code is isolated in `src/gnome_dashboard/window/` so that a Wayland backend (which needs a small GNOME Shell extension) can be added without touching sources or widgets.
- **Display only.** The window passes every click through to the desktop, so widgets cannot be clicked or dragged; positions come from the YAML.
- **Desktop icons.** Widgets are drawn over desktop icons where they overlap; the icons stay clickable.
- **History lives in memory.** Graphs start empty after a restart unless the source backfills with `emit_series` (as `http_json` and `sqlite` can).
- **Plugins are ordinary Python** running with your privileges, and every `.py` file in a plugin folder is executed on load. Only put scripts there that you trust. Helper modules imported by a plugin are not reloaded on save; restart the dashboard after changing those.

## Development

```bash
uv pip install -e ".[dev,mqtt]"
.venv/bin/python -m pytest
```

| Path | Contents |
|---|---|
| `src/gnome_dashboard/store.py` | latest values, history, staleness |
| `src/gnome_dashboard/scheduler.py` | one thread per source, retries with backoff |
| `src/gnome_dashboard/sources/` | the source API (`base.py`) and built-in sources |
| `src/gnome_dashboard/widgets/` | the widget API (`base.py`) and built-in widgets |
| `src/gnome_dashboard/config.py`, `layout.py`, `dashboard.py` | YAML to positioned widgets |
| `src/gnome_dashboard/window/` | window backends (X11 desktop layer, plain window) |
| `src/gnome_dashboard/app.py`, `cli.py` | main loop, hot reload, commands |
