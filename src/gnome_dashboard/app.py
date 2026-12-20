"""The running application: windows, timers, and reloading when files change."""

from __future__ import annotations

import logging
import signal
from pathlib import Path

from ._gi import GLib, Gio
from .config import ConfigError, load_config
from .dashboard import Dashboard
from .layout import Rect
from .plugins import build_registry
from .scheduler import Scheduler
from .store import DataStore
from .window import get_backend, resolve_screen

log = logging.getLogger(__name__)

REDRAW_DELAY_MS = 80      # coalesce bursts of updates into one redraw
RELOAD_DELAY_MS = 400     # editors write files in several steps


def load_dashboard(config_path: Path, store: DataStore | None = None) -> Dashboard:
    """Read the configuration and plugins and build the dashboard.
    Raises ConfigError with every problem found."""
    config = load_config(config_path)
    registry = build_registry(config.plugin_dirs)
    return Dashboard(config, registry, store)


def _post(fn, *args) -> None:
    """Run ``fn`` on the GTK main loop (sources call this from their threads)."""

    def call():
        fn(*args)
        return GLib.SOURCE_REMOVE

    GLib.idle_add(call)


class App:
    def __init__(self, config_path: Path, windowed: bool = False):
        self.config_path = Path(config_path)
        self.store = DataStore()
        self.dashboard = load_dashboard(self.config_path, self.store)  # may raise ConfigError
        self.loop = GLib.MainLoop()
        self.backend = get_backend(windowed, on_close=self.quit)
        self.scheduler: Scheduler | None = None
        self.windows: dict[str, object] = {}
        self._screens = []
        self._dirty: set[str] = set()
        self._flush_id = 0
        self._reload_id = 0
        self._monitors: list = []

    # ------------------------------------------------------------------ lifecycle

    def run(self) -> int:
        self.store.subscribe(self._on_data)
        self.backend.on_screens_changed(self._rebuild_windows)
        self._rebuild_windows()
        self._start_sources()
        self._watch_files()
        GLib.timeout_add_seconds(1, self._on_tick)
        for signum in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, self._on_signal)
        log.info(
            "running with %d source(s) and %d widget(s) on the %s backend",
            len(self.dashboard.sources), sum(1 for _ in self.dashboard.leaves()), self.backend.name,
        )
        try:
            self.loop.run()
        finally:
            if self.scheduler is not None:
                self.scheduler.stop()
        return 0

    def quit(self) -> None:
        self.loop.quit()

    def _on_signal(self) -> bool:
        self.quit()
        return GLib.SOURCE_REMOVE

    def _start_sources(self) -> None:
        self.scheduler = Scheduler(self.store, post=_post)
        self.scheduler.start(self.dashboard.sources)

    # ------------------------------------------------------------------ windows

    def _rebuild_windows(self) -> None:
        for window in self.windows.values():
            window.destroy()
        self.windows = {}
        self._screens = self.backend.screens()
        used = {}
        for spec in self.dashboard.monitor_specs():
            screen = resolve_screen(spec, self._screens)
            if screen is not None:
                used[screen.key] = screen
        self._layout()
        for key, screen in used.items():
            self.windows[key] = self.backend.create_window(screen, self._drawer(key))

    def _layout(self) -> None:
        areas = {screen.key: screen.workarea for screen in self._screens}

        def screen_for(spec):
            screen = resolve_screen(spec, self._screens)
            return screen.key if screen is not None else None

        self.dashboard.layout(areas, screen_for)

    def _drawer(self, key: str):
        def draw(ctx, clip: Rect | None):
            self.dashboard.draw(ctx, key, clip)

        return draw

    def _queue(self, rects_by_screen: dict) -> None:
        for key, rects in rects_by_screen.items():
            window = self.windows.get(key)
            if window is not None:
                for rect in rects:
                    window.queue_draw(rect)

    # ------------------------------------------------------------------ redraws

    def _on_data(self, keys: set[str]) -> None:
        self._dirty |= keys
        if not self._flush_id:
            self._flush_id = GLib.timeout_add(REDRAW_DELAY_MS, self._flush)

    def _flush(self) -> bool:
        self._flush_id = 0
        keys, self._dirty = self._dirty, set()
        self._queue(self.dashboard.rects_for_keys(keys))
        return GLib.SOURCE_REMOVE

    def _on_tick(self) -> bool:
        self._queue(self.dashboard.tick())
        return GLib.SOURCE_CONTINUE

    # ------------------------------------------------------------------ reload

    def _watch_files(self) -> None:
        for monitor in self._monitors:
            monitor.cancel()
        self._monitors = []
        for path in self.dashboard.watch_paths:
            if path is None:
                continue
            file = Gio.File.new_for_path(str(path))
            try:
                if Path(path).is_dir():
                    monitor = file.monitor_directory(Gio.FileMonitorFlags.NONE, None)
                else:
                    monitor = file.monitor_file(Gio.FileMonitorFlags.NONE, None)
            except GLib.Error as exc:
                log.warning("cannot watch %s for changes: %s", path, exc.message)
                continue
            monitor.connect("changed", self._on_file_changed)
            self._monitors.append(monitor)

    def _on_file_changed(self, _monitor, file, _other, _event) -> None:
        name = file.get_basename() or ""
        if name.startswith(".") or name.endswith(("~", ".swp", ".tmp", ".pyc")) or name == "__pycache__":
            return
        if self._reload_id:
            GLib.source_remove(self._reload_id)
        self._reload_id = GLib.timeout_add(RELOAD_DELAY_MS, self._reload)

    def _reload(self) -> bool:
        self._reload_id = 0
        try:
            dashboard = load_dashboard(self.config_path, self.store)
        except ConfigError as exc:
            # Keep showing the last good configuration, with the problem on screen.
            log.error("reload failed, keeping the previous configuration:\n  %s", "\n  ".join(exc.errors))
            more = f" (+{len(exc.errors) - 1} more)" if len(exc.errors) > 1 else ""
            self.dashboard.error = f"configuration not reloaded: {exc.errors[0]}{more}"
            for window in self.windows.values():
                window.queue_draw()
            return GLib.SOURCE_REMOVE
        log.info("configuration reloaded")
        if self.scheduler is not None:
            self.scheduler.stop(timeout=0.3)
        self.dashboard = dashboard
        self.store.prune(source.id for source in dashboard.sources)
        self._rebuild_windows()
        self._start_sources()
        self._watch_files()
        return GLib.SOURCE_REMOVE
