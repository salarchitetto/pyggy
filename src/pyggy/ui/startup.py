"""The start screen (canvas "Start screen"). It fills the app window; it is not a pop-up.

- First time: shown until setup is finished or skipped. Set up my own, look around with
  sample data, or restore a backup.
- Coming back: shown only when a password is set. Monty sleeps until it's unlocked. With no
  password, Pyggy opens straight to Today and this screen is never shown.
- Only promise what's true: the database file itself is encrypted (SQLCipher), so it says so.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pyggy import APP_NAME, __version__, paths
from pyggy.context import DEMO, AppContext, open_demo_context, open_real_context
from pyggy.storage.db import WrongKeyError
from pyggy.ui import theme
from pyggy.ui.depth import css_gradient, mix
from pyggy.ui.dialogs import ask_text
from pyggy.ui.monty import Monty
from pyggy.ui.widgets import label
from pyggy.viewmodels.greeting import hello, household_names, join_names

MAX_PASSPHRASE_TRIES = 3
TEXT_LEFT, TEXT_WIDTH = 64, 580


def _big_button(text: str, kind: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setProperty("startButton", kind or "plain")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class StartWindow(QWidget):
    """The whole-window start screen. Emits ``chosen`` with "real", "demo" or "restore", or
    ``unlocked`` with an open context."""

    chosen = Signal(str)
    unlocked = Signal(object)

    def __init__(self, prefs: QSettings) -> None:
        super().__init__()
        self.prefs = prefs
        self.setWindowTitle(APP_NAME.title())
        self.setMinimumSize(1100, 700)
        self.monty = Monty(500, coils=3, parent=self)
        self.mark = Monty(30, head=True)

        top = QHBoxLayout()
        top.setContentsMargins(TEXT_LEFT, 30, 48, 0)
        top.addWidget(self.mark)
        word = QLabel("Pyggy")
        word.setObjectName("startWord")
        top.addWidget(word)
        top.addStretch()

        self.pages = QStackedWidget()
        self.pages.setFixedWidth(TEXT_WIDTH)
        self.pages.addWidget(self._first_page())
        self.pages.addWidget(self._back_page())
        self.pages.addWidget(self._opening_page())
        mid = QHBoxLayout()
        mid.setContentsMargins(TEXT_LEFT, 0, 0, 0)
        mid.addWidget(self.pages)
        mid.addStretch()

        foot = label(f"Version {__version__}. Pyggy doesn’t give financial advice.", muted=True)
        foot.setContentsMargins(TEXT_LEFT, 0, 0, 26)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addStretch(1)
        lay.addLayout(mid)
        lay.addStretch(1)
        lay.addWidget(foot)
        theme.manager().changed.connect(self.update)

    # -- pages -----------------------------------------------------------------------------
    def _first_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        h1 = QLabel("See where your money stands")
        h1.setObjectName("startTitle")
        h1.setWordWrap(True)
        lay.addWidget(h1)
        p = QLabel(
            "Pyggy brings your accounts together on this computer and tells you what "
            "changed, in plain words."
        )
        p.setObjectName("startLead")
        p.setWordWrap(True)
        lay.addWidget(p)
        lay.addSpacing(26)
        row = QHBoxLayout()
        row.setSpacing(12)
        own = _big_button("Set up my own", "primary")
        own.clicked.connect(lambda: self.chosen.emit("real"))
        sample = _big_button("Look around with sample data")
        sample.clicked.connect(lambda: self.chosen.emit(DEMO))
        restore = _big_button("Restore a backup", "quiet")
        restore.clicked.connect(lambda: self.chosen.emit("restore"))
        for b in (own, sample, restore):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        lay.addSpacing(30)
        facts = QHBoxLayout()
        facts.setSpacing(20)
        for title, text in (
            (
                "It stays here",
                "Your data is kept on this computer, in an encrypted file. No account needed.",
            ),
            ("It can only look", "Pyggy can’t move or spend your money."),
            ("It shows its math", "Every estimate is marked, and you can change it."),
        ):
            col = QVBoxLayout()
            col.setSpacing(2)
            t = label(title)
            f = t.font()
            f.setWeight(f.Weight.DemiBold)
            t.setFont(f)
            col.addWidget(t)
            col.addWidget(label(text, wrap=True))
            col.addStretch()
            facts.addLayout(col, 1)
        lay.addLayout(facts)
        return w

    def _back_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.back_title = QLabel("Welcome back")
        self.back_title.setObjectName("startTitle")
        lay.addWidget(self.back_title)
        self.back_sub = QLabel("")
        self.back_sub.setObjectName("startLead")
        lay.addWidget(self.back_sub)
        lay.addSpacing(24)
        row = QHBoxLayout()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("Password")
        self.password.setObjectName("startPassword")
        self.password.setFixedWidth(300)
        self.password.returnPressed.connect(self._try_unlock)
        row.addWidget(self.password)
        unlock = _big_button("Unlock", "primary")
        unlock.clicked.connect(self._try_unlock)
        row.addWidget(unlock)
        row.addStretch()
        lay.addLayout(row)
        self.error = label("", wrap=True)
        self.error.setProperty("tone", "warn")
        lay.addWidget(self.error)
        forgot = QPushButton("Forgot your password?")
        forgot.setFlat(True)
        forgot.setProperty("startButton", "link")
        forgot.clicked.connect(self._toggle_help)
        lay.addWidget(forgot, 0, Qt.AlignmentFlag.AlignLeft)
        self.forgot_help = label(
            "Pyggy can’t reset it, because nobody else has it. You can restore a "
            "backup or start over and link your accounts again.",
            wrap=True,
            muted=True,
        )
        self.forgot_help.hide()
        lay.addWidget(self.forgot_help)
        return w

    def _toggle_help(self) -> None:
        self.forgot_help.setVisible(not self.forgot_help.isVisible())

    def _opening_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.open_title = QLabel("")
        self.open_title.setObjectName("startTitle")
        self.open_title.setWordWrap(True)
        lay.addWidget(self.open_title)
        self.open_sub = QLabel("Opening your finances.")
        self.open_sub.setObjectName("startLead")
        lay.addWidget(self.open_sub)
        return w

    # -- states ----------------------------------------------------------------------------
    def show_first(self) -> None:
        self.pages.setCurrentIndex(0)
        self.monty.set_mood("idle")
        self._show()

    def show_back(self) -> None:
        last = self.prefs.value("last_opened")
        when = ""
        if last:
            try:
                d = datetime.fromisoformat(str(last))
                when = f"Last opened {d:%A, %B} {d.day}."
            except ValueError:
                when = ""
        self.back_sub.setText(when)
        self.pages.setCurrentIndex(1)
        self.monty.set_mood("nap")  # Monty sleeps until it's unlocked
        self._show()
        self.password.setFocus()

    def show_opening(self, names: list[str]) -> None:
        who = join_names(names)
        word = hello(datetime.now().astimezone())
        self.open_title.setText(f"{word}, {who}" if who else word)
        self.pages.setCurrentIndex(2)
        self.monty.celebrate(2.0)
        self._show()

    def _show(self) -> None:
        if not self.isVisible():
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                w, h = min(1440, geo.width() - 40), min(900, geo.height() - 40)
                self.setGeometry(
                    geo.x() + (geo.width() - w) // 2, geo.y() + (geo.height() - h) // 2, w, h
                )
            self.show()
        self.raise_()

    def _try_unlock(self) -> None:
        password = self.password.text()
        if not password:
            return
        self.error.setText("")
        try:
            ctx = open_real_context(lambda _creating: password)
        except WrongKeyError:
            self.error.setText("That password didn’t open it. Check it and try again.")
            self.password.selectAll()
            return
        except Exception as exc:  # after an update: its database changes failed
            from pyggy.ui.updates import go_back

            if go_back(self, f"{type(exc).__name__}: {exc}"):
                return
            raise
        if ctx is not None:
            self.password.clear()
            self.unlocked.emit(ctx)

    # -- drawing: sky, sun and hill, then Monty placed where he never covers text ----------
    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        text_right = TEXT_LEFT + TEXT_WIDTH + 24
        room_w = self.width() - text_right - 24
        room_h = self.height() - 110
        size = int(min(700, room_w, room_h))
        self.monty.setVisible(size >= 240)
        if size >= 240:
            self.monty.setFixedSize(size, size)
            self.monty.move(self.width() - size - 24, self.height() - size - 24)

    def paintEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        c = {k: theme.manager().color(k) for k in ("card", "mist", "sky", "butter")}
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        sky = css_gradient(rect, 105)
        sky.setColorAt(0.0, c["card"])
        sky.setColorAt(0.38, c["mist"])
        sky.setColorAt(0.68, c["sky"])
        sky.setColorAt(1.0, mix(c["sky"], c["butter"], 0.6))
        p.fillRect(rect, sky)
        sun_c = QPointF(rect.right() - 390, 450)
        sun = QRadialGradient(sun_c, 410)
        sun.setColorAt(0.0, c["butter"])
        sun.setColorAt(0.44, c["butter"])
        sun.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(sun)
        p.drawEllipse(sun_c, 410, 410)
        hill = mix(c["mist"], c["card"], 0.3)
        p.setBrush(hill)
        p.drawEllipse(QRectF(rect.right() - 1000, rect.bottom() - 230, 1180, 560))
        p.end()


def ensure_names(ctx: AppContext) -> list[str]:
    from pyggy.storage.repos import planning

    try:
        db = ctx.open_db()
    except Exception:
        return []
    try:
        return household_names(planning.get_setting(db, "profile", {}) or {})
    finally:
        db.close()


def household(ctx: AppContext) -> tuple[list[str], bool]:
    """First names and whether setup is done, read from the (now unlocked) database."""
    from pyggy.storage.repos import planning

    try:
        db = ctx.open_db()
    except Exception:
        return [], False
    try:
        profile = planning.get_setting(db, "profile", {}) or {}
    finally:
        db.close()
    done = bool(profile.get("interview_done") or profile.get("name"))
    return household_names(profile), done


def password_set() -> bool:
    return paths.salt_path().exists()


def open_context(mode: str, parent: QWidget | None = None) -> AppContext | None:
    """Open demo data, or real data that needs no password (keychain key). If there is no
    keychain at all, a password is created here (the only way to protect the file then)."""
    if mode == DEMO:
        return open_demo_context()
    for attempt in range(MAX_PASSPHRASE_TRIES):

        def ask(creating: bool, attempt: int = attempt) -> str | None:
            if creating:
                return ask_text(
                    parent,
                    "Create a password",
                    "Your computer has no password store Pyggy can use, so it will protect "
                    "your data with a password. Nobody can recover it if you forget it.",
                    secret=True,
                    confirm=True,
                )
            retry = " (try again)" if attempt else ""
            return ask_text(parent, "Unlock Pyggy", f"Password{retry}:", secret=True)

        try:
            return open_real_context(ask)
        except WrongKeyError:
            continue
    QMessageBox.critical(parent, APP_NAME, "Couldn’t unlock your data with that password.")
    return None


def restore_at_start(parent: QWidget) -> bool:
    """Restore a backup before anything else exists. True when there is data to open."""
    from PySide6.QtWidgets import QFileDialog

    from pyggy.storage.backup import BACKUP_SUFFIX, WrongPassphraseError, restore_backup
    from pyggy.storage.keys import get_or_create_keychain_key
    from pyggy.storage.secrets import KeyringSecretStore

    name, _ = QFileDialog.getOpenFileName(
        parent, "Restore a backup", "", f"Pyggy backup (*{BACKUP_SUFFIX})"
    )
    if not name:
        return False
    passphrase = ask_text(parent, "Restore a backup", "The backup’s passphrase:", secret=True)
    if not passphrase:
        return False
    if not KeyringSecretStore.available():
        QMessageBox.warning(parent, APP_NAME, "Restoring needs your computer’s password store.")
        return False
    store = KeyringSecretStore()
    key, _new = get_or_create_keychain_key(store)
    from pathlib import Path

    try:
        restore_backup(Path(name), passphrase, paths.database_path(), key, store)
    except WrongPassphraseError:
        QMessageBox.warning(parent, APP_NAME, "That passphrase didn’t open the backup.")
        return False
    return True
