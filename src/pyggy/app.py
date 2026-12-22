"""Application bootstrap."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from pyggy import APP_NAME, __version__
from pyggy.context import DEMO, REAL
from pyggy.ui import theme

log = logging.getLogger(__name__)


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
    from pyggy.ui.startup import choose_mode, open_context

    prefs = QSettings(APP_NAME, APP_NAME)
    mode = choose_mode(prefs, DEMO if args.demo else REAL if args.real else None)
    if mode is None:
        return 0
    ctx = open_context(mode)
    if ctx is None:
        return 1
    log.info("started in %s mode", ctx.mode)
    window = MainWindow(ctx, settings=prefs)
    if window.pref_bool("hide_on_open", False):
        window.hide_action.setChecked(True)
    if not (args.tray and window.tray_icon is not None):
        window.show()
    auto = window.pref_bool("auto_sync", True)
    QTimer.singleShot(0, lambda: window.refresh(sync=auto))
    return app.exec()
