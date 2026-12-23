"""Application bootstrap."""

from __future__ import annotations

import argparse
import logging
import os
import time
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from pyggy import APP_NAME, __version__
from pyggy.context import DEMO, REAL
from pyggy.ui import theme

log = logging.getLogger(__name__)
MIN_START_SECONDS = 1.6


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, add_help=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--demo", action="store_true", help="open the fictional demo household")
    group.add_argument("--real", action="store_true", help="open your own data")
    parser.add_argument("--data-dir", type=Path, help="use this folder for your data")
    parser.add_argument("--self-test", action="store_true", help="check bundled libraries")
    parser.add_argument("--tray", action="store_true", help="start hidden in the system tray")
    args, _unknown = parser.parse_known_args(list(argv[1:]))  # Qt adds its own flags
    return args


def create_app(argv: Sequence[str]) -> QApplication:
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(list(argv))
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)
    app.setDesktopFileName(APP_NAME)
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "resources" / "icon.png")))
    theme.apply_base_style(app)
    return app


def run(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    if args.data_dir:
        os.environ["PYGGY_DATA_DIR"] = str(args.data_dir)

    from pyggy.logging_setup import setup_logging

    setup_logging()
    app = create_app(argv)

    from pyggy.context import REAL as REAL_MODE
    from pyggy.ui import updates as app_updates
    from pyggy.ui.main_window import MainWindow
    from pyggy.ui.startup import (
        StartWindow,
        ensure_names,
        open_context,
        password_set,
        restore_at_start,
    )

    update_note, update_notes = app_updates.launch_note()
    if update_note is not None and update_note.kind == "busy":
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(
            None, "Pyggy", "Pyggy is updating. It opens again by itself in a moment."
        )
        return 0

    prefs = QSettings(APP_NAME, APP_NAME)
    forced = DEMO if args.demo else REAL if args.real else None
    start = StartWindow(prefs)
    state: dict[str, object] = {}

    def launch(ctx: object, *, greet: bool = False) -> None:
        log.info("started in %s mode", ctx.mode)  # type: ignore[attr-defined]
        real = not ctx.is_demo  # type: ignore[attr-defined]
        if real and not app_updates.check_after_open(start, ctx.secrets):  # type: ignore[attr-defined]
            return  # the new version can't read the keys: going back to the old one
        window = MainWindow(ctx, settings=prefs)  # type: ignore[arg-type]
        state["window"] = window
        if update_note is not None and real:
            window.updates.show_note(update_note, update_notes)
        if window.pref_bool("hide_on_open", False):
            window.hide_action.setChecked(True)
        if start.isVisible():
            window.setGeometry(start.geometry())
        started = time.monotonic()
        shown = {"done": False}

        def hand_over(*_a: object) -> None:
            if shown["done"]:
                return
            shown["done"] = True
            if not (args.tray and window.tray_icon is not None):
                window.show()
                QTimer.singleShot(0, window._maybe_first_run)
            start.close()

        if greet:

            def ready(*_a: object) -> None:
                if ready in window.snapshot_listeners:
                    window.snapshot_listeners.remove(ready)
                wait = max(0, int((MIN_START_SECONDS - (time.monotonic() - started)) * 1000))
                QTimer.singleShot(wait, hand_over)

            window.snapshot_listeners.append(ready)
            QTimer.singleShot(10_000, hand_over)
        else:
            hand_over()
        QTimer.singleShot(0, lambda: window.refresh(sync=window.pref_bool("auto_sync", True)))

    def chosen(mode: str) -> None:
        if mode == "restore":
            if not restore_at_start(start):
                return
            mode = REAL_MODE
        try:
            ctx = open_context(mode, start)
        except Exception as exc:  # e.g. the database changes of a new version failed
            if app_updates.go_back(start, f"{type(exc).__name__}: {exc}"):
                return
            raise
        if ctx is not None:
            launch(ctx)

    def unlocked(ctx: object) -> None:
        start.show_opening(ensure_names(ctx))  # type: ignore[arg-type]
        launch(ctx, greet=True)

    start.chosen.connect(chosen)
    start.unlocked.connect(unlocked)
    setup_done = str(prefs.value("first_run_done", "false")).lower() in ("true", "1")
    if forced == DEMO:
        chosen(DEMO)
    elif password_set():
        start.show_back()  # coming back with a password: Monty sleeps until it's unlocked
    elif forced == REAL or setup_done:
        chosen(REAL_MODE)  # no password: straight to Today
    else:
        start.show_first()  # first time: until setup is finished or skipped
    if not start.isVisible() and "window" not in state:
        return 1
    return app.exec()
