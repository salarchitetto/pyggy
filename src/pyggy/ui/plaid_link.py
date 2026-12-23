"""Plaid keys and bank links (canvas "Paste your Plaid keys", "Link accounts" and the note
"Plaid keys and bank links").

- No keys saved: a three-step card. 1, get the free keys ("Open Plaid's site" opens the sign-up
  page in the default browser). 2, paste the client ID and the Production secret (both masked);
  "Test and save" checks them with Plaid's Production environment first, and says so if the
  secret is the Sandbox one. 3, link banks here, one at a time, all with this one pair.
- One pair of keys per person, two people at most. Every bank a person links uses their pair.
- Link opens Plaid Hosted Link in the default browser (never an embedded web view). Pyggy shows
  "Waiting for you to finish in your browser" and checks /link/token/get until it's done;
  "I've signed in" checks at once; Cancel stops waiting.
- "Linked so far" comes from Pyggy's own records (Plaid can't list a person's banks from keys),
  with any waiting banks, then "Link another". Before linking, a person who already has banks
  is warned that linking one again uses another of their 10 links, and that a broken sign-in is
  fixed with Reconnect (update mode) instead.
- Keys and access tokens live only in the OS password store.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QMessageBox, QVBoxLayout, QWidget

from pyggy.connectors.plaid.client import Environment
from pyggy.services import plaid
from pyggy.ui.widgets import Card, button, label
from pyggy.viewmodels import format as fmt

if TYPE_CHECKING:
    from pyggy.storage.repos.accounts import Connection
    from pyggy.ui.main_window import MainWindow

SIGNUP_URL = "https://dashboard.plaid.com/signup"
POLL_MS = 3000
WAIT_LIMIT_MS = 30 * 60 * 1000  # a Hosted Link URL lives for 30 minutes


def open_url(window: Any, url: str) -> None:
    """The default browser. Tests and screenshots replace ``window.open_url``."""
    opener = getattr(window, "open_url", None)
    if callable(opener):
        opener(url)
    else:
        QDesktopServices.openUrl(QUrl(url))


def client_factory(window: Any) -> plaid.ClientFactory:
    override = getattr(window, "plaid_client_factory", None)
    return override if override is not None else plaid.default_client_factory()


class LinkSession(QObject):
    """One bank sign-in in the browser: start, wait (polling), finish or cancel."""

    changed = Signal()
    finished = Signal(str)  # what to tell the person

    def __init__(
        self, window: MainWindow, person: int, reconnect: Connection | None = None
    ) -> None:
        super().__init__(window)
        self.window_ref, self.person, self.reconnect = window, person, reconnect
        self.start: plaid.LinkStart | None = None
        self.waiting = False
        self._checking = False
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.check_now)
        self.limit = QTimer(self)
        self.limit.setSingleShot(True)
        self.limit.timeout.connect(lambda: self._end("The sign-in link expired. Link again."))

    def begin(self) -> None:
        ctx, make, person, reconnect = (
            self.window_ref.ctx,
            client_factory(self.window_ref),
            self.person,
            self.reconnect,
        )

        def work(db: Any) -> plaid.LinkStart:
            return plaid.start_link(db, ctx.secrets, make, reconnect, person)

        def started(start: plaid.LinkStart) -> None:
            self.start, self.waiting = start, True
            open_url(self.window_ref, start.url)
            self.timer.start()
            self.limit.start(WAIT_LIMIT_MS)
            self.changed.emit()

        def failed(message: str, _details: str) -> None:
            self._end(f"Plaid couldn’t start the sign-in: {message}")

        self.window_ref.background.run(_with_db(ctx, work), started, failed)

    def reopen(self) -> None:
        if self.start is not None:
            open_url(self.window_ref, self.start.url)

    def check_now(self) -> None:
        """Poll /link/token/get (also "I've signed in")."""
        if self.start is None or self._checking or not self.waiting:
            return
        self._checking = True
        ctx, make, start = self.window_ref.ctx, client_factory(self.window_ref), self.start

        def work(db: Any) -> plaid.LinkStatus:
            env = plaid.get_environment(db)
            return plaid.check_link(db, ctx.secrets, make, start, env)

        self.window_ref.background.run(
            _with_db(ctx, work), self._status, lambda m, _d: self._checked_failed(m)
        )

    def _checked_failed(self, message: str) -> None:
        self._checking = False

    def _status(self, status: plaid.LinkStatus) -> None:
        self._checking = False
        if not self.waiting or status.state is plaid.LinkState.PENDING:
            return
        self.timer.stop()
        self.limit.stop()
        if status.state is plaid.LinkState.EXITED:
            self._end(status.message or "The sign-in was closed before it finished.")
            return
        ctx, make, reconnect, start = (
            self.window_ref.ctx,
            client_factory(self.window_ref),
            self.reconnect,
            self.start,
        )

        def finish(db: Any) -> str:
            env = plaid.get_environment(db)
            if reconnect is not None:
                plaid.mark_reconnected(db, reconnect.id)
                conn = reconnect
            else:
                conn = plaid.complete_new_link(
                    db, ctx.secrets, make, status, env, start.person if start else self.person
                )
            outcome = plaid.sync_connection(db, ctx.secrets, make, conn)
            if outcome.error:
                return f"Linked {conn.institution}, but the first sync failed: {outcome.error}"
            return f"Linked {conn.institution}."

        self.window_ref.background.run(
            _with_db(ctx, finish), self._end, lambda m, _d: self._end(f"Linking failed: {m}")
        )

    def cancel(self) -> None:
        self._end("")

    def _end(self, message: str) -> None:
        self.timer.stop()
        self.limit.stop()
        self.waiting = False
        self.changed.emit()
        self.finished.emit(message)


def _with_db(ctx: Any, fn: Callable[[Any], Any]) -> Callable[[], Any]:
    def task() -> Any:
        with ctx.open_db() as db:
            return fn(db)

    return task


class KeysCard(Card):
    """The three steps, for a person with no keys yet."""

    def __init__(self, window: MainWindow, person: int, saved: Callable[[], None]) -> None:
        super().__init__("")
        self.window_ref, self.person, self.saved = window, person, saved
        steps = QVBoxLayout()
        steps.setSpacing(14)
        one = QVBoxLayout()
        one.addWidget(label("1  Get your free Plaid keys", name="cardTitle"))
        one.addWidget(
            label(
                "Plaid is the service that talks to your banks. Sign up for its free Trial "
                "plan, then open its Keys page. Copy the Production secret, not the Sandbox one.",
                wrap=True,
            )
        )
        row = QHBoxLayout()
        row.addWidget(button("Open Plaid’s site", lambda: open_url(window, SIGNUP_URL)))
        row.addStretch()
        one.addLayout(row)
        steps.addLayout(one)
        two = QVBoxLayout()
        two.addWidget(label("2  Paste them here", name="cardTitle"))
        self.client_id = QLineEdit()
        self.client_id.setPlaceholderText("Client ID")
        self.secret = QLineEdit()
        self.secret.setPlaceholderText("Production secret")
        for field in (self.client_id, self.secret):
            field.setEchoMode(QLineEdit.EchoMode.Password)  # both masked
        fields = QHBoxLayout()
        fields.addWidget(self.client_id)
        fields.addWidget(self.secret)
        self.save_button = button("Test and save", self.test_and_save, kind="primary")
        fields.addWidget(self.save_button)
        two.addLayout(fields)
        self.message = label("", wrap=True)
        two.addWidget(self.message)
        two.addWidget(
            label(
                "Pyggy checks them with Plaid first. Your keys stay in this computer’s "
                "password store.",
                muted=True,
                wrap=True,
            )
        )
        steps.addLayout(two)
        three = QVBoxLayout()
        three.addWidget(label("3  Then link your banks", name="cardTitle"))
        three.addWidget(
            label(
                "You do that here in Pyggy, one bank at a time, with the Link a bank button "
                "that appears here once your keys are saved. All of them use this one pair "
                "of keys.",
                wrap=True,
                muted=True,
            )
        )
        steps.addLayout(three)
        self.body.addLayout(steps)

    def test_and_save(self) -> None:
        cid, secret = self.client_id.text(), self.secret.text()
        ctx, make, person = self.window_ref.ctx, client_factory(self.window_ref), self.person
        self.save_button.setEnabled(False)
        self.message.setText("Checking with Plaid…")

        def work(db: Any) -> str:
            problem = plaid.check_production_keys(make, cid, secret)
            if not problem:
                plaid.save_production_keys(db, ctx.secrets, cid, secret, person)
            return problem

        def done(problem: str) -> None:
            self.save_button.setEnabled(True)
            if problem:
                self.message.setText(problem)
                return
            self.client_id.clear()
            self.secret.clear()
            self.window_ref.notify("Plaid keys saved on this computer.")
            self.saved()
            self.window_ref.refresh(sync=False)  # Production is now in use

        self.window_ref.background.run(
            _with_db(ctx, work), done, lambda m, _d: done(f"Couldn’t check the keys: {m}")
        )


class PersonPlaid(QWidget):
    """One person's Plaid: keys, then "Linked so far", waiting banks and Link another."""

    def __init__(self, window: MainWindow, person: int, changed: Callable[[], None]) -> None:
        super().__init__()
        self.window_ref, self.person, self.on_change = window, person, changed
        self.session: LinkSession | None = None
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)

    def refresh_view(self, has_keys: bool, two: bool) -> None:
        _clear(self.lay)
        snap = self.window_ref.snapshot
        names = fmt.first_names(snap.profile if snap else {})
        if not has_keys:
            self.lay.addWidget(KeysCard(self.window_ref, self.person, self.on_change))
            return
        card = Card(f"{names[self.person]}’s banks" if two else "Your banks")
        card.body.addWidget(label("✓ Plaid keys saved on this computer", muted=True))
        env = Environment(snap.plaid_environment) if snap else Environment.SANDBOX
        conns = [r.connection for r in (snap.connections if snap else ())]
        linked = plaid.linked_so_far(conns, self.person, env)
        waiting_accounts = set((snap.left_out or {}).keys()) if snap else set()
        if linked or (self.session and self.session.waiting):
            card.body.addWidget(label("Linked so far", name="cardTitle"))
        for c in linked:
            note = ""
            if c.status == "needs_reauth":
                note = " · needs signing in again: use Reconnect in Connections"
            elif snap and any(
                r.account.id in waiting_accounts and r.account.institution == c.institution
                for r in snap.accounts
            ):
                note = " · waiting: is it a joint account?"
            card.body.addWidget(label(f"✓ {c.institution}{note}"))
        if self.session is not None and self.session.waiting:
            card.body.addWidget(self._waiting_row())
        else:
            row = QHBoxLayout()
            row.addWidget(
                button("Link another" if linked else "Link a bank", self.link, kind="primary")
            )
            row.addStretch()
            card.body.addLayout(row)
            card.body.addWidget(
                label("Opens your browser. Pyggy updates when you’re done.", muted=True)
            )
        self.lay.addWidget(card)

    def _waiting_row(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(label("Waiting for you to finish in your browser", name="cardTitle"))
        lay.addWidget(
            label(
                "You sign in on your bank’s own page, so Pyggy never sees your password.",
                muted=True,
                wrap=True,
            )
        )
        row = QHBoxLayout()
        session = self.session
        if session is not None:
            row.addWidget(button("I’ve signed in", session.check_now, kind="primary"))
            row.addWidget(button("Open the browser again", session.reopen))
            row.addWidget(button("Cancel", session.cancel))
        row.addStretch()
        lay.addLayout(row)
        return w

    def link(self) -> None:
        snap = self.window_ref.snapshot
        if snap is None:
            return
        env = Environment(snap.plaid_environment)
        conns = [r.connection for r in snap.connections]
        warning = plaid.relink_warning(conns, self.person, env)
        if warning and (
            QMessageBox.question(self, "Link another bank?", warning + "\n\nLink a new bank?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        session = LinkSession(self.window_ref, self.person)
        session.changed.connect(self.on_change)
        session.finished.connect(self._finished)
        self.session = session
        session.begin()
        self.on_change()

    def _finished(self, message: str) -> None:
        self.session = None
        if message:
            self.window_ref.notify(message)
            self.window_ref.refresh(sync=False)
        self.on_change()


class AddPersonForm(Card):
    """+ Add another person: both names, their client ID and Production secret, the privacy
    line, then Save their keys (checked with Production first) or Not now."""

    def __init__(self, window: MainWindow, done: Callable[[], None]) -> None:
        super().__init__("Add another person")
        self.window_ref, self.done = window, done
        self.body.addWidget(
            label(
                "They use their own free Plaid account, with their own keys. Pyggy keeps your "
                "accounts and theirs apart, and can also show them together.",
                wrap=True,
            )
        )
        snap = window.snapshot
        profile = snap.profile if snap else {}
        self.mine = QLineEdit(str(profile.get("name") or ""))
        self.mine.setPlaceholderText("Your name")
        self.theirs = QLineEdit()
        self.theirs.setPlaceholderText("Their name")
        self.cid = QLineEdit()
        self.cid.setPlaceholderText("Their client ID")
        self.secret = QLineEdit()
        self.secret.setPlaceholderText("Their Production secret")
        for f in (self.cid, self.secret):
            f.setEchoMode(QLineEdit.EchoMode.Password)
        names = QHBoxLayout()
        names.addWidget(self.mine)
        names.addWidget(self.theirs)
        self.body.addLayout(names)
        keys = QHBoxLayout()
        keys.addWidget(self.cid)
        keys.addWidget(self.secret)
        self.body.addLayout(keys)
        self.body.addWidget(
            label(
                "Anyone who opens Pyggy on this computer can see both people’s accounts.",
                muted=True,
                wrap=True,
            )
        )
        self.message = label("", wrap=True)
        self.body.addWidget(self.message)
        row = QHBoxLayout()
        self.save = button("Save their keys", self._save, kind="primary")
        row.addWidget(self.save)
        row.addWidget(button("Not now", done))
        row.addStretch()
        self.body.addLayout(row)

    def _save(self) -> None:
        mine, theirs = self.mine.text().strip(), self.theirs.text().strip()
        cid, secret = self.cid.text(), self.secret.text()
        if not theirs:
            self.message.setText("Add their name first.")
            return
        ctx, make = self.window_ref.ctx, client_factory(self.window_ref)
        self.save.setEnabled(False)
        self.message.setText("Checking with Plaid…")

        def work(db: Any) -> str:
            from pyggy.services import people

            problem = plaid.check_production_keys(make, cid, secret)
            if problem:
                return problem
            plaid.save_production_keys(db, ctx.secrets, cid, secret, 2)
            if mine:
                people.set_name(db, 1, mine)
            people.set_name(db, 2, theirs)
            return ""

        def finished(problem: str) -> None:
            self.save.setEnabled(True)
            if problem:
                self.message.setText(problem)
                return
            self.window_ref.notify(f"{theirs}’s Plaid keys saved on this computer.")
            self.window_ref.refresh(sync=False)
            self.done()

        self.window_ref.background.run(
            _with_db(ctx, work), finished, lambda m, _d: finished(f"Couldn’t check the keys: {m}")
        )


class LinkPanel(QWidget):
    """Both people's Plaid, side by side when there are two."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window_ref = window
        self.people = {
            1: PersonPlaid(window, 1, self.refresh_view),
            2: PersonPlaid(window, 2, self.refresh_view),
        }
        self.adding = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.row = QHBoxLayout()
        self.row.addWidget(self.people[1], 1)
        self.row.addWidget(self.people[2], 1)
        lay.addLayout(self.row)
        self.extra = QVBoxLayout()
        lay.addLayout(self.extra)

    def has_keys(self, person: int) -> bool:
        """Keys for the environment in use, or Production keys just saved (saving switches
        Pyggy to Production before the next refresh has run)."""
        snap = self.window_ref.snapshot
        env = Environment(snap.plaid_environment) if snap else Environment.SANDBOX
        secrets = self.window_ref.ctx.secrets
        try:
            return plaid.has_keys(secrets, env, person) or plaid.has_keys(
                secrets, Environment.PRODUCTION, person
            )
        except Exception:
            return False

    def refresh_view(self) -> None:
        one, two = self.has_keys(1), self.has_keys(2)
        self.people[1].refresh_view(one, two)
        self.people[2].setVisible(two)
        if two:
            self.people[2].refresh_view(True, True)
        _clear(self.extra)
        if one and not two:
            if self.adding:
                self.extra.addWidget(AddPersonForm(self.window_ref, self._stop_adding))
            else:
                row = QHBoxLayout()
                row.addWidget(button("+ Add another person", self._start_adding))
                row.addWidget(
                    label(
                        "Two people at most, each with their own Plaid keys and 10 free links.",
                        muted=True,
                    ),
                    1,
                )
                self.extra.addLayout(row)

    def _start_adding(self) -> None:
        self.adding = True
        self.refresh_view()

    def _stop_adding(self) -> None:
        self.adding = False
        self.refresh_view()


def _clear(layout: QVBoxLayout | QHBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())  # type: ignore[arg-type]
