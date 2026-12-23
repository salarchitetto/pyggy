"""The built-in model's download, owned by the window so it carries on while you use Pyggy.

Shows size, percent and time left from the bytes really received; Pause and Cancel; picks up
where it left off after quitting. When it finishes, the assistant switches to the built-in
model and the empty state opens.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from pyggy.assistant import download as dl
from pyggy.ui.widgets import button, label

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class _Signals(QObject):
    progress = Signal(object)
    finished = Signal(bool)  # True: complete; False: paused
    failed = Signal(str)


class _Job(QRunnable):
    def __init__(self) -> None:
        super().__init__()
        self.signals = _Signals()
        self.stop = threading.Event()

    def run(self) -> None:
        try:
            done = dl.download(progress=self.signals.progress.emit, stop=self.stop)
        except dl.DownloadError as exc:
            self.signals.failed.emit(str(exc))
        except OSError as exc:
            self.signals.failed.emit(f"The download couldn’t be saved: {exc.strerror or exc}.")
        else:
            self.signals.finished.emit(done)


class DownloadController(QObject):
    changed = Signal()

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window_ref = window
        self.job: _Job | None = None
        self.last: dl.Progress | None = None
        self.error = ""

    @property
    def running(self) -> bool:
        return self.job is not None

    def start(self) -> None:
        if self.job is not None:
            return
        self.error = ""
        job = _Job()
        job.signals.progress.connect(self._progress)
        job.signals.finished.connect(self._finished)
        job.signals.failed.connect(self._failed)
        self.job = job
        QThreadPool.globalInstance().start(job)
        self.changed.emit()

    def pause(self) -> None:
        if self.job is not None:
            self.job.stop.set()

    def cancel(self) -> None:
        self.pause()
        self.job = None
        dl.remove()
        self.last = None
        self.changed.emit()

    def _progress(self, p: dl.Progress) -> None:
        self.last = p
        self.changed.emit()

    def _finished(self, done: bool) -> None:
        self.job = None
        if done:
            from pyggy.assistant import session

            def work(db: Any) -> None:
                s = session.load_settings(db)
                session.save_settings(
                    db,
                    session.AssistantSettings(
                        True, "builtin", dl.BUILTIN_MODEL.name, s.single_purchases, s.keep_chats
                    ),
                )

            self.window_ref.write(work, "The built-in model is ready.")
        self.changed.emit()

    def _failed(self, message: str) -> None:
        self.job = None
        self.error = message
        self.changed.emit()


def controller(window: Any) -> DownloadController:
    ctl = getattr(window, "model_download", None)
    if ctl is None:
        ctl = DownloadController(window)
        window.model_download = ctl
    return ctl


def _size(n: int) -> str:
    return f"{n / 1e9:.1f} GB"


def _left(seconds: float | None) -> str:
    if seconds is None:
        return "working out the time left"
    m = int(seconds // 60)
    return f"about {m} min left" if m >= 1 else "less than a minute left"


class BuiltinChoice(QWidget):
    """The Built in option: what it needs, then Download / progress / Pause / Cancel."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        from pyggy.assistant import builtin

        self.ctl = controller(window)
        m = dl.BUILTIN_MODEL
        from pyggy.ui.monty import Monty

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        self.monty = Monty(40)  # asleep while downloading
        self.monty.hide()
        head.addWidget(self.monty)
        head.addWidget(label(f"Built in: {m.label}, {_size(m.size)}", name="cardTitle"), 1)
        lay.addLayout(head)
        mem = dl.memory_gb()
        try:
            disk = dl.free_disk_gb()
        except OSError:
            disk = 0.0
        need = f"Needs {m.memory_gb} GB of memory."
        if mem:
            need += f" This computer has {mem:.0f} GB, and {disk:.0f} GB free."
        lay.addWidget(label(need, muted=True, wrap=True))
        self.status = label("", wrap=True)
        lay.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        self.go = button("Download", self.ctl.start, kind="primary")
        self.pause = button("Pause", self.ctl.pause)
        self.cancel = button("Cancel", self.ctl.cancel)
        for b in (self.go, self.pause, self.cancel):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(
            label(
                "You can keep using Pyggy. The download carries on, and picks up where it left "
                "off if you quit. It’s the only thing the assistant ever fetches, and it sends "
                "nothing about you.",
                muted=True,
                wrap=True,
            )
        )
        self.has_engine = builtin.available()
        self.ctl.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        m = dl.BUILTIN_MODEL
        try:
            ready, have = dl.is_ready(), dl.received()
        except OSError:
            ready, have = False, 0
        p = self.ctl.last
        if not self.has_engine:
            self.status.setText(
                "This copy of Pyggy doesn’t include the built-in model. Use Ollama or LM Studio."
            )
        elif ready:
            self.status.setText("Downloaded and checked. Ready to use.")
        elif self.ctl.error:
            self.status.setText(self.ctl.error)
        elif self.ctl.running and p is not None:
            self.status.setText(
                f"{_size(p.done)} of {_size(p.total)}, {p.percent:.0f}%, {_left(p.seconds_left)}"
            )
        elif have:
            self.status.setText(f"Paused at {_size(have)} of {_size(m.size)}.")
        else:
            self.status.setText("")
        done = p.done if (p and self.ctl.running) else have
        self.bar.setVisible(not ready and (self.ctl.running or have > 0))
        self.bar.setValue(int(1000 * done / m.size) if m.size else 0)
        self.go.setText("Resume" if have and not self.ctl.running else "Download")
        self.go.setVisible(self.has_engine and not ready and not self.ctl.running)
        self.pause.setVisible(self.ctl.running)
        self.monty.setVisible(self.ctl.running)
        if self.ctl.running:
            self.monty.set_mood("nap")
        self.cancel.setVisible(self.ctl.running or (have > 0 and not ready))
