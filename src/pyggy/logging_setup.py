"""Local log file only. Logs record events and errors, never amounts, tokens or keys."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from types import TracebackType

from pyggy import paths
from pyggy.redact import RedactingFilter


def setup_logging() -> None:
    log_file = paths.data_dir() / "pyggy.log"
    handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    paths.make_private(log_file)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    # httpx logs every request URL at INFO, and some services put the key in the URL.
    for noisy in ("httpx", "httpcore", "urllib3", "keyring"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    def hook(kind: type[BaseException], value: BaseException, tb: TracebackType | None) -> None:
        logging.getLogger("pyggy").critical("uncaught error", exc_info=(kind, value, tb))
        sys.__excepthook__(kind, value, tb)

    sys.excepthook = hook
