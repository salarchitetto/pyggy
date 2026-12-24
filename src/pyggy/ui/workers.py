"""Run slow work (syncing, imports, building screens) off the UI thread."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger(__name__)


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str, str)  # short message, traceback


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:
            log.exception("background task failed")
            # errors written for people (``plain = True``) show as they are, without the type
            short = str(exc) if getattr(exc, "plain", False) else f"{type(exc).__name__}: {exc}"
            self.signals.failed.emit(short, traceback.format_exc())
        else:
            self.signals.done.emit(result)


class Background(QObject):
    """Starts tasks and delivers their results back on the UI thread."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self._running: set[_Task] = set()

    def run(
        self,
        fn: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str, str], None] | None = None,
    ) -> None:
        task = _Task(fn)
        self._running.add(task)

        def finished(result: Any) -> None:
            self._running.discard(task)
            if on_done:
                on_done(result)

        def failed(message: str, details: str) -> None:
            self._running.discard(task)
            if on_error:
                on_error(message, details)

        task.signals.done.connect(finished)
        task.signals.failed.connect(failed)
        self.pool.start(task)

    @property
    def busy(self) -> bool:
        return bool(self._running)

    def wait(self, msecs: int = 30_000) -> bool:
        return self.pool.waitForDone(msecs)
