"""The update helper's own small window, and the command-line modes it runs in.

- ``--apply-update <plan>``: run by the kept copy of the old version after Pyggy closes.
  Shows "Updating Pyggy" with its steps, installs, has the new version check itself, then
  opens it, or puts everything back.
- ``--verify-update <plan>``: run by the new version once, with no window: does it start,
  do its database changes work, can it read every key the old version could?
- ``--rollback-update <plan>``: run by the old copy when the new version's database changes
  failed after unlocking: put the old version and the backup back.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget

from pyggy import __version__

log = logging.getLogger(__name__)


def _setup_log(layout_root: Path) -> None:
    from logging.handlers import RotatingFileHandler

    layout_root.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        layout_root / "helper.log", maxBytes=500_000, backupCount=1, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def main_apply(plan_path: str) -> int:
    from pyggy.updates import apply
    from pyggy.updates.installers import SystemRunner, for_kind

    layout = apply.Layout(Path(plan_path).parent)
    _setup_log(layout.root)
    plan = apply.load_plan(layout)
    if plan is None:
        return 2
    runner = SystemRunner()
    installer = for_kind(plan.kind, runner)
    result: dict[str, str] = {}
    window = _HelperWindow.create(plan.to_version)

    def work() -> None:
        try:
            result["status"] = apply.run_helper(
                layout,
                installer=installer,
                runner=runner,
                on_step=window.step if window is not None else None,
            )
        except Exception:
            log.exception("the update helper failed")
            result["status"] = apply.FAILED
        if window is not None:
            window.finish()

    if window is None:
        work()
    else:
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        window.run()
        thread.join()
    return 0 if result.get("status") in (apply.VERIFIED, apply.VERIFIED_NO_DB) else 1


def main_rollback(plan_path: str) -> int:
    from pyggy.updates import apply
    from pyggy.updates.installers import SystemRunner, for_kind

    layout = apply.Layout(Path(plan_path).parent)
    _setup_log(layout.root)
    plan = apply.load_plan(layout)
    if plan is None:
        return 2
    runner = SystemRunner()
    status = apply.run_rollback(layout, installer=for_kind(plan.kind, runner), runner=runner)
    return 0 if status == apply.ROLLED_BACK else 1


def main_verify(plan_path: str) -> int:
    """The new version's check on itself. No window, no questions."""
    from pyggy import paths
    from pyggy.storage.db import connect
    from pyggy.storage.secrets import DB_KEY, KeyringSecretStore, SecretStoreError
    from pyggy.updates import apply

    layout = apply.Layout(Path(plan_path).parent)
    _setup_log(layout.root)
    plan = apply.load_plan(layout)
    if plan is None:
        return 2
    store = KeyringSecretStore() if KeyringSecretStore.available() else None
    open_db = None
    if plan.db_path and not paths.salt_path().exists() and store is not None:
        try:
            key = store.get(DB_KEY)
        except SecretStoreError:
            key = None
        if key is None:
            apply.set_status(layout, plan, apply.FAILED, "can't read the database key")
            return 1
        db_path = Path(plan.db_path)

        def open_db() -> object:
            return connect(db_path, key)

    def smoke() -> None:
        import pyggy.ui.main_window  # noqa: F401 - the screens load
        from pyggy.selftest import check_sqlcipher

        check_sqlcipher()

    if plan.secrets and store is None:
        apply.set_status(layout, plan, apply.FAILED, "the password store isn't available")
        return 1
    return apply.verify_new_version(
        layout,
        open_db=open_db,  # type: ignore[arg-type]
        store=store,
        smoke=smoke,
        current=__version__,
    )


class _Signals(QObject):
    step = Signal(int)
    done = Signal()


class _HelperWindow:
    """A small Qt window with the design's "Updating Pyggy" steps."""

    def __init__(self, app: QApplication, screen: QWidget, signals: _Signals) -> None:
        self.app = app
        self.screen = screen
        self.signals = signals

    @classmethod
    def create(cls, version: str) -> _HelperWindow | None:
        try:
            from pyggy.ui import theme
            from pyggy.ui.update_card import UpdatingScreen

            existing = QApplication.instance()
            app = existing if isinstance(existing, QApplication) else QApplication([])
            theme.apply_base_style(app)
            screen = UpdatingScreen(version)
            screen.set_step(1)
            screen.resize(720, 520)
            screen.setWindowTitle("Updating Pyggy")
            signals = _Signals()
            signals.step.connect(screen.set_step)
            signals.done.connect(app.quit)
            screen.show()
        except Exception:
            log.exception("no window for the update helper; carrying on without one")
            return None
        return cls(app, screen, signals)

    def step(self, name: str) -> None:
        self.signals.step.emit({"install": 1, "open": 2}.get(name, 0))  # queued to the UI

    def finish(self) -> None:
        self.signals.done.emit()

    def run(self) -> None:
        self.app.exec()
