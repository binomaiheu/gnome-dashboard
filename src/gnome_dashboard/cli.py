"""Command line entry point: ``gnome-dashboard <command>``."""

from __future__ import annotations

import argparse
import inspect
import logging
import sys
import time
from pathlib import Path

from .config import DEFAULT_CONFIG, ConfigError

AUTOSTART_FILE = Path("~/.config/autostart/gnome-dashboard.desktop").expanduser()


def _fail(error: ConfigError, path: Path) -> int:
    print(f"{error.path or path}: {len(error.errors)} problem(s)", file=sys.stderr)
    for message in error.errors:
        print(f"  - {message}", file=sys.stderr)
    return 1


def _config_path(args) -> Path:
    return Path(args.config).expanduser() if args.config else DEFAULT_CONFIG


def _missing_config(path: Path) -> bool:
    if path.exists():
        return False
    print(f"no configuration at {path}\nCreate a starter one with:  gnome-dashboard init", file=sys.stderr)
    return True


# --------------------------------------------------------------------------- run


def cmd_run(args) -> int:
    path = _config_path(args)
    if _missing_config(path):
        return 1
    from .app import App

    try:
        app = App(path, windowed=args.windowed)
    except ConfigError as error:
        return _fail(error, path)
    return app.run()


# --------------------------------------------------------------------------- check


def _short(value, limit: int = 48) -> str:
    text = f"{value:.4g}" if isinstance(value, float) else repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def cmd_check(args) -> int:
    path = _config_path(args)
    if _missing_config(path):
        return 1
    from .app import load_dashboard
    from .scheduler import Scheduler
    from .store import normalize_key, source_of

    try:
        dashboard = load_dashboard(path)
    except ConfigError as error:
        return _fail(error, path)
    widgets = list(dashboard.leaves())
    print(f"{path}: OK ({len(dashboard.sources)} sources, {len(widgets)} widgets)")
    for message in dashboard.registry.errors:
        print(f"  warning: {message}")
    if not args.probe:
        return 0

    # Run every source briefly and report what it actually publishes.
    print(f"\nrunning sources for {args.wait:g} s ...")
    store = dashboard.store
    scheduler = Scheduler(store)
    scheduler.start(dashboard.sources)
    time.sleep(args.wait)
    scheduler.stop()

    problems = 0
    for source in dashboard.sources:
        state = store.source_state(source.id)
        kind = "streaming" if source.is_streaming() else f"every {source.interval:g} s"
        print(f"\n{source.id}  ({type(source).type_name()}, {kind})")
        if state is not None and state.error:
            print(f"  ERROR  {state.error}")
            problems += 1
            continue
        keys = store.keys(source.id)
        if not keys:
            print("  no data yet" + ("" if source.is_streaming() else " (try a longer --wait)"))
            continue
        # A mapping with many members (per-day totals, say) is shown as one line.
        collapsed = [k for k in keys if isinstance(store.latest(k), dict) and len(store.latest(k)) > 8]
        for key in keys:
            value = store.latest(key)
            if key in collapsed:
                print(f"  {key:<34} {{{len(value)} entries}}")
            elif not isinstance(value, dict) and not any(key.startswith(c + ".") for c in collapsed):
                print(f"  {key:<34} {_short(value)}")

    print()
    for leaf in widgets:
        for key in leaf.widget.keys():
            source_id = source_of(key)
            provided = store.keys(source_id)
            if provided and normalize_key(key) not in provided:
                fields = ", ".join(k.split(".", 1)[1] for k in provided)
                print(f"  {leaf.path}: key {key!r} is not published by source {source_id!r} (it has: {fields})")
                problems += 1
    print("all widget keys found" if not problems else f"{problems} problem(s)")
    return 1 if problems else 0


# --------------------------------------------------------------------------- list


def _doc(cls) -> str:
    return (inspect.getdoc(cls) or "").replace("``", "'")


def _summary(cls) -> str:
    return _doc(cls).split("\n\n")[0].replace("\n", " ")


def _describe(name: str, cls, options: dict | None, origin: str) -> None:
    print(f"{name}  ({origin})\n")
    doc = _doc(cls)
    if doc:
        print("  " + doc.replace("\n", "\n  ") + "\n")
    if options is None:
        print("  accepts any parameters")
    elif options:
        print("  options:")
        for key, default in options.items():
            print(f"    {key:<14} {default!r}")


def cmd_list(args) -> int:
    from .plugins import build_registry
    from .config import load_config

    plugin_dirs = []
    path = _config_path(args)
    if path.exists():
        try:
            plugin_dirs = load_config(path).plugin_dirs
        except ConfigError:
            pass
    registry = build_registry(plugin_dirs)

    if args.name:
        if args.name in registry.sources:
            cls = registry.sources[args.name]
            _describe(args.name, cls, cls.defaults, f"source, {registry.origin[args.name]}")
        if args.name in registry.widgets:
            cls = registry.widgets[args.name]
            _describe(args.name, cls, cls.all_defaults(), f"widget, {registry.origin[args.name]}")
        if args.name not in registry.sources and args.name not in registry.widgets:
            print(f"no source or widget type named {args.name!r}", file=sys.stderr)
            return 1
        return 0

    for title, table in (("Sources", registry.sources), ("Widgets", registry.widgets)):
        print(f"{title}:")
        for name in sorted(table, key=lambda n: (registry.origin[n] != "built-in", n)):
            print(f"  {name:<28} {_summary(table[name])}")
        print()
    print("Layout: column, row (stack their children)")
    for message in registry.errors:
        print(f"warning: {message}")
    print("\nDetails for one type:  gnome-dashboard list NAME")
    return 0


# --------------------------------------------------------------------------- render


def cmd_render(args) -> int:
    path = _config_path(args)
    if _missing_config(path):
        return 1
    import cairo

    from .app import load_dashboard
    from .layout import Rect
    from .scheduler import Scheduler
    from .theme import parse_color

    try:
        width, height = (int(part) for part in args.size.lower().split("x"))
    except ValueError:
        print(f"--size must look like 1920x1080, got {args.size!r}", file=sys.stderr)
        return 1
    try:
        dashboard = load_dashboard(path)
    except ConfigError as error:
        return _fail(error, path)

    dashboard.layout({"image": Rect(0, 0, width, height)}, lambda spec: "image")
    scheduler = Scheduler(dashboard.store)
    scheduler.start(dashboard.sources)
    time.sleep(args.wait)
    scheduler.stop()

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)
    background = args.background
    if background and Path(background).expanduser().is_file():
        image = cairo.ImageSurface.create_from_png(str(Path(background).expanduser()))
        factor = max(width / image.get_width(), height / image.get_height())
        ctx.save()
        ctx.scale(factor, factor)
        ctx.set_source_surface(image, 0, 0)
        ctx.paint()
        ctx.restore()
    elif background and background != "none":
        try:
            ctx.set_source_rgba(*parse_color(background))
        except ValueError as exc:
            print(f"--background: {exc}, or give the path of a PNG file", file=sys.stderr)
            return 1
        ctx.paint()
    dashboard.draw(ctx, "image")
    output = Path(args.output).expanduser()
    surface.write_to_png(str(output))
    print(f"wrote {output} ({width}x{height})")
    return 0


# --------------------------------------------------------------------------- init / autostart


def cmd_init(args) -> int:
    path = _config_path(args)
    if path.exists():
        print(f"{path} already exists; not overwriting it", file=sys.stderr)
        return 1
    starter = Path(__file__).with_name("starter.yaml").read_text(encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / "plugins").mkdir(exist_ok=True)
    path.write_text(starter, encoding="utf-8")
    print(f"wrote {path}\nplugin scripts go in {path.parent / 'plugins'}\nstart it with:  gnome-dashboard run")
    return 0


def cmd_autostart(args) -> int:
    if args.action == "disable":
        if AUTOSTART_FILE.exists():
            AUTOSTART_FILE.unlink()
            print(f"removed {AUTOSTART_FILE}")
        else:
            print("autostart was not enabled")
        return 0
    path = _config_path(args).resolve()
    if _missing_config(path):
        return 1
    AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART_FILE.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=GNOME Dashboard\n"
        "Comment=Monitoring widgets on the desktop\n"
        f'Exec="{sys.executable}" -m gnome_dashboard run -c "{path}"\n'
        "X-GNOME-Autostart-enabled=true\n"
        "X-GNOME-Autostart-Delay=3\n"
        "NoDisplay=true\n",
        encoding="utf-8",
    )
    print(f"wrote {AUTOSTART_FILE}; the dashboard will start at login")
    return 0


# --------------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gnome-dashboard",
        description="Monitoring widgets on the GNOME desktop, from Python sources and a YAML layout.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log debug messages")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name, handler, help_text):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.add_argument("-c", "--config", help=f"configuration file (default: {DEFAULT_CONFIG})")
        sub.set_defaults(handler=handler)
        return sub

    run = add("run", cmd_run, "show the dashboard on the desktop")
    run.add_argument("--windowed", action="store_true", help="use a normal window instead of the desktop layer")

    check = add("check", cmd_check, "validate the configuration")
    check.add_argument("--probe", action="store_true",
                       help="also run the sources briefly and list the keys they publish")
    check.add_argument("--wait", type=float, default=3.0, help="seconds to run sources with --probe")

    listing = add("list", cmd_list, "list the available source and widget types")
    listing.add_argument("name", nargs="?", help="show the details of one type")

    render = add("render", cmd_render, "draw the dashboard to a PNG file")
    render.add_argument("-o", "--output", default="dashboard.png", help="PNG file to write")
    render.add_argument("--size", default="1920x1080", help="image size, WIDTHxHEIGHT")
    render.add_argument("--wait", type=float, default=3.0, help="seconds to collect data before drawing")
    render.add_argument("--background", default="#20242c",
                        help="a colour, the path of a PNG, or 'none' for transparent")

    add("init", cmd_init, "write a starter configuration")

    autostart = add("autostart", cmd_autostart, "start the dashboard at login")
    autostart.add_argument("action", choices=["enable", "disable"])
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        return args.handler(args)
    except KeyboardInterrupt:
        return 130
    except ImportError as exc:
        if "Cairo bridge" in str(exc):
            print(exc, file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
