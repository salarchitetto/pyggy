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

    from pyggy.ui.main_window import MainWindow
    from pyggy.ui.startup import StartScreen, choose_mode, household, open_context
    from pyggy.viewmodels.greeting import greeting

    prefs = QSettings(APP_NAME, APP_NAME)
    quiet = bool(args.tray)  # started at login into the tray: no start screen
    screen = None if quiet else StartScreen()
    mode = choose_mode(prefs, DEMO if args.demo else REAL if args.real else None, screen)
    if mode is None:
        return 0
    if screen is not None:
        screen.status("Opening Pyggy", "Unlocking your data…")
        screen.show_centered()
    started = time.monotonic()
    ctx = open_context(mode)
    if ctx is None:
        return 1
    log.info("started in %s mode", ctx.mode)
    window = MainWindow(ctx, settings=prefs)
    if window.pref_bool("hide_on_open", False):
        window.hide_action.setChecked(True)
    if screen is not None:
        names, done = household(ctx)
        done = done or window.pref_bool("first_run_done", False)
        words = greeting(screen.now, names, setup_done=done, demo=ctx.is_demo)
        screen.status(words.title, words.line)
    shown = False

    def hand_over(*_args: object) -> None:
        nonlocal shown
        if shown:
            return
        shown = True
        if hand_over in window.snapshot_listeners:
            window.snapshot_listeners.remove(hand_over)
        if not (args.tray and window.tray_icon is not None):
            window.show()
            QTimer.singleShot(0, window._maybe_first_run)
        if screen is not None:
            screen.close()

    if screen is None:
        hand_over()
    else:
        # Keep the greeting up long enough to read, and never longer than 10 seconds.
        def when_ready(*_args: object) -> None:
            if when_ready in window.snapshot_listeners:
                window.snapshot_listeners.remove(when_ready)
            wait = max(0, int((MIN_START_SECONDS - (time.monotonic() - started)) * 1000))
            QTimer.singleShot(wait, hand_over)

        window.snapshot_listeners.append(when_ready)
        QTimer.singleShot(10_000, hand_over)
    auto = window.pref_bool("auto_sync", True)
    QTimer.singleShot(0, lambda: window.refresh(sync=auto))
    return app.exec()
