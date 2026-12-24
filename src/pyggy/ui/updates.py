"""App updates in the window: when to check, the corner card, downloading and installing.

The work itself is in ``pyggy.updates``; this decides when, and shows it. The card follows
the canvas note "App updates": it waits while a sync, an import, setup or a backup is
running, and nothing installs without a click.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from pyggy import __version__
from pyggy.updates import apply, schedule
from pyggy.updates import check as checker
from pyggy.updates import download as dl
from pyggy.updates.install_kind import Install, can_update_itself, detect
from pyggy.updates.installers import Installer, Runner, SystemRunner, for_kind
from pyggy.updates.manifest import DOWNLOAD_PAGE, Manifest

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow
    from pyggy.ui.update_card import UpdateCard, UpdateToast, UpdatingScreen

log = logging.getLogger(__name__)
PREFIX = "updates/"
TICK_MS = 1500


class _Bridge(QObject):
    """Results from worker threads, delivered on the UI thread."""

    checked = Signal(object, bool)  # CheckResult, manual
    check_failed = Signal(str, bool)
    progress = Signal(int, int)
    downloaded = Signal(object)  # Path
    download_failed = Signal(str, str)
    prepared = Signal(object)  # Plan
    prepare_failed = Signal(str, str)


def _send(signal: Any, *args: object) -> None:
    """Emit from a worker thread. The window can close while the work is still running, and
    its bridge goes with it; then there's nobody left to tell."""
    try:
        signal.emit(*args)
    except RuntimeError:  # "Signal source has been deleted"
        log.debug("an update result came in after the window closed")


def _when(value: object) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


class UpdateController(QObject):
    """One per window. Everything outside (network, installers, disk, clock) can be swapped
    in tests."""

    changed = Signal()  # for Settings

    def __init__(
        self,
        window: MainWindow,
        *,
        transport: httpx.BaseTransport | None = None,
        install: Install | None = None,
        layout: apply.Layout | None = None,
        runner: Runner | None = None,
        installer: Installer | None = None,
        keys: tuple[bytes, ...] | None = None,
        now: Callable[[], datetime] | None = None,
        space: Callable[[Path], int] = dl.free_bytes,
        current: str = __version__,
    ) -> None:
        super().__init__(window)
        self.window = window
        self.transport = transport
        self.install = install or detect()
        self._layout = layout
        self.runner = runner or SystemRunner()
        self._installer = installer
        self.keys = keys
        self.now = now or (lambda: datetime.now().astimezone())
        self.space = space
        self.current = current
        self.bridge = _Bridge(self)
        self.bridge.checked.connect(self._on_checked)
        self.bridge.check_failed.connect(self._on_check_failed)
        self.bridge.progress.connect(self._on_progress)
        self.bridge.downloaded.connect(self._on_downloaded)
        self.bridge.download_failed.connect(self._on_download_failed)
        self.bridge.prepared.connect(self._on_prepared)
        self.bridge.prepare_failed.connect(self._on_prepare_failed)
        self.manifest: Manifest | None = None
        self.staged: Path | None = None
        self.state: str | None = None  # the card to show when Pyggy isn't busy
        self.extra: dict[str, Any] = {}
        self.checking = False
        self.downloading = False
        self.installing = False
        self.install_on_close = False
        self.check_error = ""
        self._cancel = threading.Event()
        self._undo: tuple[schedule.UpdatePrefs, str | None] | None = None
        self.card: UpdateCard | None = None
        self.toast: UpdateToast | None = None
        self.screen: UpdatingScreen | None = None
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

    # -- where things are ----------------------------------------------------------------------
    @property
    def layout(self) -> apply.Layout:
        if self._layout is None:
            self._layout = apply.Layout.default()
        return self._layout

    @property
    def self_update(self) -> bool:
        return can_update_itself(self.install)

    def installer(self) -> Installer:
        return self._installer or for_kind(self.install.kind, self.runner)

    @property
    def enabled_here(self) -> bool:
        """Updates are checked with your own data open, not the sample household."""
        return not self.window.ctx.is_demo

    # -- preferences (Settings, Later, Skip) ---------------------------------------------------
    def prefs(self) -> schedule.UpdatePrefs:
        p = self.window.prefs

        def text(key: str) -> str | None:
            value = p.value(PREFIX + key, "")
            return str(value) if value else None

        return schedule.UpdatePrefs(
            enabled=bool(p.value(PREFIX + "enabled", True, type=bool)),
            ahead=bool(p.value(PREFIX + "ahead", False, type=bool)),
            last_check=_when(p.value(PREFIX + "last_check", "")),
            later_until=_when(p.value(PREFIX + "later_until", "")),
            later_version=text("later_version"),
            skipped=text("skipped"),
        )

    def save_prefs(self, prefs: schedule.UpdatePrefs) -> None:
        p = self.window.prefs
        p.setValue(PREFIX + "enabled", prefs.enabled)
        p.setValue(PREFIX + "ahead", prefs.ahead)
        for key in ("last_check", "later_until"):
            value = getattr(prefs, key)
            p.setValue(PREFIX + key, value.isoformat() if value else "")
        p.setValue(PREFIX + "later_version", prefs.later_version or "")
        p.setValue(PREFIX + "skipped", prefs.skipped or "")
        self.changed.emit()

    def set_enabled(self, on: bool) -> None:
        self.save_prefs(replace(self.prefs(), enabled=on))

    def set_ahead(self, on: bool) -> None:
        self.save_prefs(replace(self.prefs(), ahead=on))

    # -- busy: never show the card during a sync, an import, setup or a backup -----------------
    def busy(self) -> bool:
        w = self.window
        setup = w.setup_view is not None and w.root_stack.currentWidget() is w.setup_view
        return bool(
            w._refreshing
            or w.background.busy  # imports, backups and other work in the background
            or setup
            or QApplication.activeModalWidget() is not None
            or self.installing
        )

    # -- checking ------------------------------------------------------------------------------
    def after_refresh(self) -> None:
        """After the morning sync: the daily check, once a day at most."""
        if not self.enabled_here or self.checking:
            return
        if schedule.check_due(self.prefs(), self.now()):
            self.check(manual=False)

    def check_now(self) -> None:
        self.check(manual=True)

    def check(self, *, manual: bool) -> None:
        if self.checking:
            return
        self.checking = True
        self.check_error = ""
        self.changed.emit()
        transport, keys, bridge = self.transport, self.keys, self.bridge

        def work() -> None:
            try:
                with checker.make_client(transport) as client:
                    result = checker.check(client, keys=keys)
            except checker.CheckError as exc:
                _send(bridge.check_failed, f"{exc.reason}: {exc}", manual)
            except Exception as exc:  # a check must never disturb Pyggy
                _send(bridge.check_failed, f"{type(exc).__name__}: {exc}", manual)
            else:
                _send(bridge.checked, result, manual)

        threading.Thread(target=work, daemon=True, name="update-check").start()

    def _on_checked(self, result: checker.CheckResult, manual: bool) -> None:
        self.checking = False
        prefs = schedule.checked(self.prefs(), self.now())
        self.save_prefs(prefs)
        if not result.newer:
            self.manifest = None
            self.changed.emit()
            return
        self.manifest = result.manifest
        self.changed.emit()
        if manual or schedule.should_ask(result.manifest, self.current, prefs, self.now()):
            if prefs.ahead and self.self_update and not manual:
                self.start_download(quiet=True)
            else:
                self.want("ask")

    def _on_check_failed(self, message: str, manual: bool) -> None:
        """Log it and stay quiet. Check now says so in Settings, in one muted line."""
        self.checking = False
        log.warning("update check failed: %s", message)
        if manual:
            self.check_error = "Couldn’t check just now. Pyggy will try again tomorrow."
        self.changed.emit()

    # -- the card ------------------------------------------------------------------------------
    def want(self, state: str | None, **extra: Any) -> None:
        self.state = state
        self.extra = extra
        if state is None and self.card is not None:
            self.card.hide()
        self._tick()

    def _ensure_widgets(self) -> None:
        if self.card is None:
            from pyggy.ui.update_card import UpdateCard, UpdateToast

            self.card = UpdateCard(self.act, self.window.centralWidget())
            self.toast = UpdateToast(self.undo, self.window.centralWidget())

    def card_state(self) -> str | None:
        return self.state

    def _tick(self) -> None:
        if self.state is None:
            return
        if self.busy():
            if self.card is not None and self.card.isVisible() and not self.installing:
                self.card.hide()
            return
        self._ensure_widgets()
        if self.card is None:
            return
        if not self.card.isVisible() or self.card.property("state") != self._key():
            self._show_card()

    def _key(self) -> str:
        return f"{self.state}:{self.manifest.version if self.manifest else ''}"

    def _show_card(self) -> None:
        from pyggy.ui.update_card import card_text

        if self.card is None or self.state is None:
            return
        m = self.manifest
        version = self.extra.get("version") or (m.version if m else "")
        notes = self.extra.get("notes") or (m.notes if m else ())
        text = card_text(
            self.state,
            version=version,
            current=self.extra.get("current", self.current),
            notes=notes,
            security=bool(m and m.security),
            self_update=self.self_update,
            space=self.extra.get("space", ""),
        )
        if self.toast is not None:
            self.toast.hide()
        self.card.setProperty("state", self._key())
        self.card.show_text(text)

    def place(self) -> None:
        if self.card is not None and self.card.isVisible():
            self.card.place()
        if self.screen is not None:
            self.screen.setGeometry(self.window.rect())

    def show_note(self, note: apply.StartNote, notes: tuple[str, ...] = ()) -> None:
        """After an update: "You're on Pyggy 1.0", or "The update didn't work"."""
        if note.kind == "done":
            self.want("done", version=note.version, notes=notes)
        elif note.kind == "back":
            self.want("back", version=note.version, current=note.previous or self.current)

    # -- the buttons ---------------------------------------------------------------------------
    def act(self, action: str) -> None:
        m = self.manifest
        if action == "update":
            if not self.self_update:
                self.open_download_page()
            elif m is None:
                self.want(None)
            else:
                self.start_download()
        elif action == "download_page":
            self.open_download_page()
        elif action == "later" and m is not None:
            self._remember_undo()
            self.save_prefs(schedule.later(self.prefs(), m, self.now()))
            self.want(None)
            self._show_toast("later")
        elif action == "skip" and m is not None and schedule.can_skip(m):
            self._remember_undo()
            self.save_prefs(schedule.skip(self.prefs(), m))
            self.want(None)
            self._show_toast("skip")
        elif action == "cancel":
            self._cancel.set()
            self.want("ask")
        elif action == "restart":
            self.install_update(reopen=True)
        elif action == "on_close":
            self._undo = (self.prefs(), "ready")
            self.install_on_close = True
            self.want(None)
            self._show_toast("close")
        else:  # dismiss, Got it, Close, or Later on a card with nothing to put off
            self.want(None)

    def open_download_page(self) -> None:
        page = self.manifest.page if self.manifest else DOWNLOAD_PAGE
        QDesktopServices.openUrl(QUrl(page))
        if self.manifest is not None:  # don't ask again tomorrow
            self.save_prefs(schedule.later(self.prefs(), self.manifest, self.now()))
        self.want(None)

    def _remember_undo(self) -> None:
        self._undo = (self.prefs(), self.state)

    def undo(self) -> None:
        if self._undo is None:
            return
        prefs, state = self._undo
        self._undo = None
        self.install_on_close = False
        self.save_prefs(prefs)
        self._hide_toast()
        self.want(state or "ask")

    def _show_toast(self, kind: str) -> None:
        from pyggy.ui.update_card import toast_text

        self._ensure_widgets()
        if self.toast is None:
            return
        m = self.manifest
        self.toast.show_message(
            toast_text(kind, version=m.version if m else "", security=bool(m and m.security))
        )
        self._toast_timer.start(8000)

    def _hide_toast(self) -> None:
        if self.toast is not None:
            self.toast.hide()

    # -- downloading ---------------------------------------------------------------------------
    def download_folder(self) -> tuple[Path, str | None]:
        """The AppImage downloads next to itself, so the final rename is one step."""
        if self.install.kind == "appimage" and self.install.target is not None:
            m = self.manifest
            return self.install.target.parent, f".{m.version if m else 'new'}.pyggy-update"
        return self.layout.downloads, None

    def start_download(self, *, quiet: bool = False) -> None:
        m = self.manifest
        asset = m.asset(self.install.kind) if m else None
        if m is None or asset is None:
            self.open_download_page()
            return
        if self.downloading:
            return
        self.downloading = True
        self._cancel.clear()
        if not quiet:
            self.want("down")
        folder, name = self.download_folder()
        transport, bridge, cancel, space = self.transport, self.bridge, self._cancel, self.space

        def work() -> None:
            try:
                with checker.make_client(transport) as client:
                    path = dl.download(
                        client,
                        asset,
                        folder,
                        name=name,
                        progress=lambda a, b: _send(bridge.progress, a, b),
                        cancelled=cancel.is_set,
                        space=space,
                    )
            except dl.DownloadError as exc:
                _send(bridge.download_failed, exc.reason, str(exc))
            except Exception as exc:
                _send(bridge.download_failed, "offline", f"{type(exc).__name__}: {exc}")
            else:
                _send(bridge.downloaded, path)

        threading.Thread(target=work, daemon=True, name="update-download").start()

    def _on_progress(self, received: int, total: int) -> None:
        if self.card is not None and self.state == "down":
            self.card.set_progress(received, total)

    def _on_downloaded(self, path: Path) -> None:
        self.downloading = False
        self.staged = path
        self.want("ready")

    def _on_download_failed(self, reason: str, message: str) -> None:
        self.downloading = False
        log.warning("update download failed (%s): %s", reason, message)
        if reason == "cancelled":
            return
        size = self.manifest.asset(self.install.kind) if self.manifest else None
        space = f"{(size.size if size else 0) / 1e6 + 60:.0f} MB" if reason == "disk" else ""
        self.want({"unsafe": "unsafe", "disk": "disk"}.get(reason, "offline"), space=space)

    # -- installing ----------------------------------------------------------------------------
    def install_update(self, *, reopen: bool) -> None:
        """Restart now: let any sync finish, back up and check the backup, then close."""
        if self.installing or self.manifest is None or self.staged is None:
            return
        self.installing = True
        self.window.sync_timer.stop()  # no new sync starts now
        if self.card is not None:
            self.card.hide()
        self._show_screen()
        self._wait_for_sync(lambda: self._prepare(reopen))

    def _show_screen(self) -> None:
        from pyggy.ui.update_card import UpdatingScreen

        if self.screen is None:
            m = self.manifest
            self.screen = UpdatingScreen(m.version if m else "", self.window.centralWidget())
        self.screen.setGeometry(self.window.rect())
        self.screen.set_step(0)
        self.screen.show()
        self.screen.raise_()

    def _wait_for_sync(self, then: Callable[[], None]) -> None:
        if self.window._refreshing or self.window.background.busy:
            QTimer.singleShot(250, lambda: self._wait_for_sync(then))
            return
        then()

    def _data(self) -> apply.Data | None:
        ctx = self.window.ctx
        if ctx.is_demo:
            return None
        return apply.Data(ctx.db_path, ctx.key, ctx.secrets, ctx.key_source, ctx.open_db)

    def _prepare(self, reopen: bool) -> None:
        if self.manifest is None or self.staged is None:
            return
        kwargs = self._prepare_kwargs(reopen)
        bridge = self.bridge

        def work() -> None:
            try:
                plan = apply.prepare(**kwargs)
            except apply.PrepareError as exc:
                _send(bridge.prepare_failed, exc.reason, str(exc))
            except Exception as exc:
                _send(bridge.prepare_failed, "backup", f"{type(exc).__name__}: {exc}")
            else:
                _send(bridge.prepared, plan)

        threading.Thread(target=work, daemon=True, name="update-prepare").start()

    def _prepare_kwargs(self, reopen: bool) -> dict[str, Any]:
        return {
            "layout": self.layout,
            "install": self.install,
            "installer": self.installer(),
            "manifest": self.manifest,
            "staged": self.staged,
            "data": self._data(),
            "reopen": reopen,
            "current": self.current,
            "space": self.space,
        }

    def _on_prepared(self, plan: apply.Plan) -> None:
        try:
            apply.start_helper(self.layout, plan, self.installer(), self.runner)
        except Exception as exc:
            log.exception("couldn't start the update helper")
            apply.set_status(self.layout, plan, apply.REPORTED, str(exc))
            self._on_prepare_failed("backup", str(exc))
            return
        if self.screen is not None:
            self.screen.set_step(1)
        QTimer.singleShot(400, self.window.quit_app)

    def _on_prepare_failed(self, reason: str, message: str) -> None:
        log.warning("update stopped before installing (%s): %s", reason, message)
        self.installing = False
        if self.screen is not None:
            self.screen.hide()
        if self.window.pref_bool("auto_sync", True) and not self.window.ctx.is_demo:
            self.window.sync_timer.start()
        if reason == "older":
            self.want(None)
            return
        need = ""
        if reason == "disk":
            need = "some space"
        self.want({"disk": "disk", "unsafe": "unsafe"}.get(reason, "backup"), space=need)

    def on_quit(self) -> None:
        """When I close Pyggy: back up, check, and hand over to the helper as Pyggy closes.
        It doesn't open Pyggy again afterwards."""
        if not self.install_on_close or self.installing or self.manifest is None:
            return
        if self.staged is None:
            return
        self.install_on_close = False
        self.installing = True
        self._show_screen()
        if self.screen is not None:
            self.screen.set_closing()
        QApplication.processEvents()
        try:
            plan = apply.prepare(**self._prepare_kwargs(reopen=False))
            apply.start_helper(self.layout, plan, self.installer(), self.runner)
        except Exception:
            log.exception("update on close stopped before installing; nothing changed")


# -- at launch -------------------------------------------------------------------------------
def launch_note(
    layout: apply.Layout | None = None,
) -> tuple[apply.StartNote | None, tuple[str, ...]]:
    """First thing at launch: finish, report or put back an update (see apply.at_start)."""
    try:
        layout = layout or apply.Layout.default()
        plan = apply.load_plan(layout)
        note = apply.at_start(layout)
    except Exception:
        log.exception("couldn't read the update plan")
        return None, ()
    return note, tuple(plan.notes) if plan is not None else ()


def check_after_open(
    parent: Any, store: Any, layout: apply.Layout | None = None, runner: Runner | None = None
) -> bool:
    """The new version opened your data after an update. If it can't read the keys the old
    version could, go back. False when Pyggy is going back (and closing)."""
    try:
        layout = layout or apply.Layout.default()
        if apply.after_open(layout, store=store):
            return True
    except Exception:
        log.exception("couldn't finish the update check")
        return True
    return not go_back(parent, "can't read the saved keys", layout, runner)


def go_back(
    parent: Any, message: str, layout: apply.Layout | None = None, runner: Runner | None = None
) -> bool:
    """The new version failed after unlocking (its database changes, or reading keys):
    the kept copy of the old version puts everything back. True when that has started."""
    import os

    from PySide6.QtWidgets import QMessageBox

    layout = layout or apply.Layout.default()
    plan = apply.load_plan(layout)
    if (
        plan is None
        or plan.to_version != __version__
        or plan.status not in (apply.VERIFIED_NO_DB, apply.FAILED)
    ):
        return False
    plan.old_pid = os.getpid()
    apply.set_status(layout, plan, apply.FAILED, message)
    try:
        run = runner or SystemRunner()
        apply.start_rollback(layout, plan, for_kind(plan.kind, run), run)
    except Exception:
        log.exception("couldn't start going back to the old version")
        return False
    QMessageBox.information(
        parent,
        "Pyggy",
        f"Pyggy {plan.to_version} couldn’t open your data, so Pyggy is going back to "
        f"{plan.from_version} and putting your data back as it was. Nothing was lost.",
    )
    QApplication.quit()
    return True
