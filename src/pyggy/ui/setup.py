"""Setup, inside the app window (canvas "Start screen and linking accounts" and "Questions").

Order: link accounts, check them, questions (Short 9 or Full 21, plus 2 with a partner and
3 with children, over up to eight pages),
finished, Today. Linking can be skipped; then pay and spending start empty and nothing says
they were worked out from accounts. Every question can be skipped, answers are saved after
each page, and "Redo the interview" in Settings opens the same pages, filled in.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui.depth import ShadowSurface
from pyggy.ui.monty import Monty
from pyggy.ui.question_widgets import Answer, make_answer
from pyggy.ui.widgets import Card, SegmentedSwitch, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels import questions as qs

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow
    from pyggy.viewmodels.snapshot import AppSnapshot


def _clear(layout: QVBoxLayout | QHBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        if item.widget() is not None:
            item.widget().deleteLater()  # type: ignore[union-attr]
        elif item.layout() is not None:
            _clear(item.layout())  # type: ignore[arg-type]


class SetupView(ShadowSurface):
    """Fills the window while setting up. ``on_done`` is called when it closes."""

    STEPS = ("Link accounts", "Check them", "Questions", "Finished")

    def __init__(self, window: MainWindow, on_done: Callable[[], None]) -> None:
        super().__init__()
        self.setObjectName("page")
        self.window_ref = window
        self.on_done = on_done
        window.snapshot_listeners.append(self._snapshot_arrived)
        self.answers: dict[str, Any] = {}
        self.full = False
        self.step = 0
        self.page_i = 0
        self.widgets: dict[str, Answer] = {}
        outer = QHBoxLayout(self)
        outer.setContentsMargins(28, 22, 22, 18)
        outer.setSpacing(18)

        main = QVBoxLayout()
        head = QHBoxLayout()
        mark = Monty(30, head=True)
        head.addWidget(mark)
        word = QLabel("Pyggy")
        word.setObjectName("startWord")
        head.addWidget(word)
        head.addSpacing(20)
        self.step_label = label("", muted=True)
        head.addWidget(self.step_label)
        head.addStretch()
        self.length = SegmentedSwitch(["Short, 9", "Full, 21"], 0)
        self.length.changed.connect(self._length_changed)
        head.addWidget(self.length)
        main.addLayout(head)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._link_page())
        self.stack.addWidget(self._check_page())
        self.q_scroll = QScrollArea()
        self.q_scroll.setWidgetResizable(True)
        self.q_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.q_body = QWidget()
        self.q_body.setObjectName("page")
        self.q_lay = QVBoxLayout(self.q_body)
        self.q_lay.setContentsMargins(0, 8, 8, 8)
        self.q_scroll.setWidget(self.q_body)
        self.stack.addWidget(self.q_scroll)
        self.stack.addWidget(self._done_page())
        main.addWidget(self.stack, 1)

        foot = QHBoxLayout()
        self.back_btn = button("Back", self._back)
        foot.addWidget(self.back_btn)
        foot.addWidget(
            label(
                "Answers are kept on this computer. Come back to them any time in Settings.",
                muted=True,
            )
        )
        foot.addStretch()
        self.skip_btn = button("Skip", self._skip)
        self.next_btn = button("Next", self._next, kind="primary")
        foot.addWidget(self.skip_btn)
        foot.addWidget(self.next_btn)
        main.addLayout(foot)
        outer.addLayout(main, 1)

        side = QVBoxLayout()
        self.side_card = Card("Your picture so far")
        self.side_card.setFixedWidth(300)
        self.side_card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Maximum)
        self.picture_rows = QVBoxLayout()
        self.side_card.body.addLayout(self.picture_rows)
        self.side_card.body.addWidget(label("Tabs you’ll see", "label"))
        self.tabs_rows = QVBoxLayout()
        self.side_card.body.addLayout(self.tabs_rows)
        side.addWidget(self.side_card)
        self.monty = Monty(220, coils=2)
        side.addWidget(self.monty, 0, Qt.AlignmentFlag.AlignHCenter)
        side.addStretch()
        outer.addLayout(side)

    # -- entry points ----------------------------------------------------------------------
    def start(self, at: str = "link") -> None:
        snap = self.window_ref.snapshot
        profile = (snap.profile if snap else {}) or {}
        saved = profile.get("answers")
        self.answers = dict(saved) if isinstance(saved, dict) else {}
        if "talk" not in self.answers:
            self.answers["talk"] = "Politely"
        linked = bool(snap and snap.accounts) and not self.window_ref.ctx.is_demo
        if snap and snap.planner:
            prefill = qs.defaults_from_accounts(
                snap.planner.month_take_home,
                snap.finances.runway.monthly_spending if snap.finances else None,
                linked,
            )
            for k, v in prefill.items():
                self.answers.setdefault(k, v)
        self.linked = linked
        # Two sets of keys means two people: fill in "Me and a partner" and each person's pay
        # from their own accounts (blank when Pyggy can't see it, never zero).
        if self._people_with_keys() >= 2:
            self.answers["two_linked"] = True
            if self.answers.get("who") not in ("Me and a partner", "Something else"):
                self.answers["who"] = "Me and a partner"
            mine = self.window_ref.by_person.get(1)
            theirs = self.window_ref.by_person.get(2)
            if mine and mine.planner and mine.planner.month_take_home > 0:
                self.answers.setdefault("pay", str(round(mine.planner.month_take_home)))
            if theirs and theirs.planner and theirs.planner.month_take_home > 0:
                pay = dict(self.answers.get("partner_pay") or {})
                pay.setdefault("take_home", str(round(theirs.planner.month_take_home)))
                self.answers["partner_pay"] = pay
        # Adding a second person later runs only: keys, link, check, joint, partner page.
        self.second_person = at == "second"
        self.step = {"link": 0, "questions": 2, "second": 0}.get(at, 0)
        self.page_i = 0
        self._show()

    # -- pages -----------------------------------------------------------------------------
    def _link_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        title = QLabel("Link your accounts")
        title.setObjectName("setupTitle")
        lay.addWidget(title)
        lay.addWidget(
            label(
                "Start with the one your pay goes into. You sign in on your bank’s "
                "own page, so Pyggy never sees your password. You can skip this: "
                "importing a file or typing in a balance never needs a key.",
                wrap=True,
            )
        )
        from pyggy.ui.plaid_link import LinkPanel

        self.link_panel = LinkPanel(self.window_ref)
        lay.addWidget(self.link_panel)
        actions = Card("No key needed")
        actions.body.addWidget(
            label(
                "Can’t find your bank? Most let you download a file, and Pyggy can read it.",
                muted=True,
                wrap=True,
            )
        )
        arow = QHBoxLayout()
        arow.addWidget(
            button("Import a file", lambda: self._page_action("accounts", "import_transactions"))
        )
        arow.addWidget(
            button("Type in a balance", lambda: self._page_action("accounts", "add_manual"))
        )
        arow.addStretch()
        actions.body.addLayout(arow)
        self.linked_text = label("", wrap=True)  # the sample household: nothing to link
        actions.body.addWidget(self.linked_text)
        lay.addWidget(actions)
        lay.addStretch()
        return w

    def _check_page(self) -> QWidget:
        """Canvas "What is each account?": both menus for every account."""
        from pyggy.ui.account_questions import AnswerTable

        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("page")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 8, 8)
        title = QLabel("What is each account?")
        title.setObjectName("setupTitle")
        lay.addWidget(title)
        lay.addWidget(
            label(
                "Pyggy filled in what your banks told it. Choose the rest, and fix anything "
                "that’s wrong.",
                wrap=True,
            )
        )
        self.joint_rows = QVBoxLayout()
        lay.addLayout(self.joint_rows)
        self.check_empty = label(
            "Nothing linked yet. That’s fine: you can add accounts any time.", muted=True
        )
        lay.addWidget(self.check_empty)
        self.check_table = AnswerTable()
        self.check_table.changed.connect(self._check_changed)
        lay.addWidget(self.check_table)
        lay.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        return w

    def _done_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        title = QLabel("You’re set up")
        title.setObjectName("setupTitle")
        lay.addWidget(title)
        lay.addWidget(
            label(
                "Everything here updates as new purchases and balances come in. "
                "You can change any answer in Settings.",
                wrap=True,
            )
        )
        row = QHBoxLayout()
        row.addWidget(button("Change an answer", lambda: self._go(2, 0)))
        row.addWidget(button("Open Pyggy", self._finish, kind="primary"))
        row.addStretch()
        lay.addSpacing(16)
        lay.addLayout(row)
        lay.addStretch()
        return w

    # -- rendering -------------------------------------------------------------------------
    def _pages(self) -> list[tuple[str, str, str]]:
        pages = qs.pages_for(self.full, self.answers)
        if getattr(self, "second_person", False):
            return [p for p in pages if p[0] == "partner"] or pages[:1]
        return pages

    def _update_counts(self) -> None:
        """Short 9 / Full 21, plus 2 with a partner and 3 with children."""
        for i, full in enumerate((False, True)):
            n = len(qs.main_questions(full, self.answers))
            b = self.length.group.button(i)
            if b is not None:
                b.setText(f"{'Full' if full else 'Short'}, {n}")

    def _show(self) -> None:
        self._update_counts()
        self.stack.setCurrentIndex(self.step)
        pages = self._pages()
        self.length.setVisible(self.step == 2)
        self.skip_btn.setVisible(self.step < 3 and self.step != 1)  # every account needs
        self.next_btn.setVisible(self.step < 3)  # an answer, so the check step can't be skipped
        self.next_btn.setEnabled(True)
        self.back_btn.setVisible(self.step > 0)
        if self.step == 0:
            self._show_link()
            self.step_label.setText("Step 1 of 4: link accounts")
        elif self.step == 1:
            self._show_check()
            self.step_label.setText("Step 2 of 4: check them")
        elif self.step == 2:
            self.page_i = max(0, min(self.page_i, len(pages) - 1))
            pid, title, sub = pages[self.page_i]
            self.step_label.setText(f"Questions, page {self.page_i + 1} of {len(pages)}")
            self._render_page(pid, title, sub)
        else:
            self.step_label.setText("Finished")
        self.next_btn.setText(
            "Next" if not (self.step == 2 and self.page_i == len(pages) - 1) else "Finish"
        )
        if self.step == 1:
            self._check_changed()
        self._render_side()

    def _render_page(self, pid: str, title: str, sub: str) -> None:
        self._render_page_body(pid, title, sub)
        if pid == "partner" and self._people_with_keys() < 2 and not self.window_ref.ctx.is_demo:
            # with one set of keys, offer to add the other person's accounts (skipping is fine)
            self.q_lay.insertWidget(
                max(0, self.q_lay.count() - 1),
                button("Add their accounts too (their own Plaid keys)", self._add_person),
            )

    def _add_person(self) -> None:
        """From the partner page: their own Plaid keys, checked before saving."""
        from pyggy.ui.people_dialog import AddPersonDialog

        env = self.window_ref.page_for("connections").current_env()  # type: ignore[attr-defined]

        def added(name: str) -> None:
            self.answers["who"] = "Me and a partner"  # two sets of keys means two people
            names = list(self.answers.get("names") or [])
            while len(names) < 2:
                names.append("")
            names[1] = names[1] or name  # never ask for a name twice
            self.answers["names"] = names
            self._show()

        AddPersonDialog(self.window_ref, env, added).exec()

    def _render_page_body(self, pid: str, title: str, sub: str) -> None:
        if pid == "partner":
            names = list(self.answers.get("names") or [])
            other = str(names[1]).strip() if len(names) > 1 and names[1] else ""
            if other:  # use names; without one, plain words ("your partner", "they")
                title = f"About {other.split()[0]}"
        _clear(self.q_lay)
        self.widgets = {}
        t = QLabel(title)
        t.setObjectName("setupTitle")
        t.setWordWrap(True)
        self.q_lay.addWidget(t)
        if pid == "pay":
            sub = (
                "Pyggy worked these out from your linked accounts. Fix anything that looks wrong."
                if self.linked
                else ""
            )
        if sub:
            self.q_lay.addWidget(label(sub, wrap=True, muted=True))
        snap = self.window_ref.snapshot
        for q in qs.page_questions(pid, self.answers, self.full):
            card = Card(q.title)
            card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            if q.help:
                card.body.addWidget(label(q.help, muted=True, wrap=True))
            kw: dict[str, Any] = {}
            if q.kind == "list_towns":
                kw = {
                    "suggestions": _town_suggestions(snap),
                    "default_state": lambda: qs.STATE_CODES.get(
                        str(self.answers.get("state") or ""), ""
                    ),
                    "ask_state": self._ask_state,
                }
            if q.id == "pay" and not self.linked:
                kw["placeholder"] = "e.g. 5,000"
            w = make_answer(q, self.answers.get(q.id, q.default), self.answers, **kw)
            w.changed.connect(lambda qid=q.id, ww=w: self._answered(qid, ww))
            self.widgets[q.id] = w
            card.body.addWidget(w)
            hint = label(qs.hint(q.id, self.answers, _today()), muted=True, wrap=True)
            hint.setObjectName(f"hint_{q.id}")
            card.body.addWidget(hint)
            self.q_lay.addWidget(card)
        self.q_lay.addStretch()

    def _answered(self, qid: str, widget: Answer) -> None:
        before = {
            q.id for q in qs.page_questions(self._pages()[self.page_i][0], self.answers, self.full)
        }
        value = widget.value()
        if value is None:
            self.answers.pop(qid, None)
        else:
            self.answers[qid] = value
        after = {
            q.id for q in qs.page_questions(self._pages()[self.page_i][0], self.answers, self.full)
        }
        if before != after or qid in ("who",):
            self._render_page(*self._pages()[self.page_i])  # follow-ups appeared or went
        else:
            for q_id in self.widgets:
                h = self.q_body.findChild(QLabel, f"hint_{q_id}")
                if h is not None:
                    h.setText(qs.hint(q_id, self.answers, _today()))
        self._update_counts()  # a partner or children add their own page
        self._render_side()

    def _render_side(self) -> None:
        _clear(self.picture_rows)
        rows = qs.picture(self.answers)
        if not rows:
            self.picture_rows.addWidget(label("Fills in as you answer.", muted=True))
        for k, v in rows:
            r = QHBoxLayout()
            r.addWidget(label(k, muted=True), 1)
            r.addWidget(label(v))
            self.picture_rows.addLayout(r)
        _clear(self.tabs_rows)
        self.tabs_rows.addWidget(label(", ".join(qs.tabs_you_will_see(self.answers)), wrap=True))

    def _snapshot_arrived(self, _snapshot: Any) -> None:
        """New figures (after saving keys or linking a bank): redraw the link step."""
        if getattr(self, "step", None) == 0 and hasattr(self, "link_panel") and self.isVisible():
            self._show_link()

    def _show_link(self) -> None:
        demo = self.window_ref.ctx.is_demo
        self.link_panel.setVisible(not demo)
        self.linked_text.setVisible(demo)
        if not demo:
            self.link_panel.refresh_view()
            return
        snap = self.window_ref.snapshot
        accts = list(snap.accounts) if snap else []
        self.linked_text.setText(
            "\n".join(
                f"✓ {(snap.mark(a.account) if snap else '')}{a.account.name} "
                f"({a.account.institution})"
                for a in accts
            )
            or "No accounts yet."
        )

    def _show_check(self) -> None:
        _clear(self.joint_rows)
        snap = self.window_ref.snapshot
        two = bool(snap and snap.has_partner) or self._people_with_keys() >= 2
        names = fmt.first_names(snap.profile if snap else {})
        pending = [p for p in (snap.joint_pairs if snap else ()) if p.answer is None]
        if pending and snap:
            acct_names = {r.account.id: r.account.name for r in snap.answer_rows}
            card = Card("Are these joint accounts?")
            card.body.addWidget(
                label(
                    "These came in from both of you. If they’re the same account, Pyggy "
                    "counts it once. Until you answer, one copy counts.",
                    wrap=True,
                )
            )
            for pair in pending:
                row = QHBoxLayout()
                row.addWidget(
                    label(
                        f"{acct_names.get(pair.a, pair.a)} ({names[1]}) and "
                        f"{acct_names.get(pair.b, pair.b)} ({names[2]})",
                        wrap=True,
                    ),
                    1,
                )
                row.addWidget(button("Yes, they’re joint", self._joint(pair.a, pair.b, True)))
                row.addWidget(button("No, they’re separate", self._joint(pair.a, pair.b, False)))
                card.body.addLayout(row)
            self.joint_rows.addWidget(card)
        rows = list(snap.answer_rows) if snap else []
        self.check_empty.setVisible(not rows)
        self.check_table.setVisible(bool(rows))
        self.check_table.set_rows(rows, snap.profile if snap else {}, two)
        self._check_changed()

    def _check_changed(self) -> None:
        """ "Looks right" only once every account has an answer ("I'm not sure" is one)."""
        if self.step != 1:
            return
        view = self.check_table.view()
        self.next_btn.setText(view.button)
        self.next_btn.setEnabled(view.ok)

    def _save_check(self) -> None:
        """Every account's two answers, as shown (prefilled ones included)."""
        from pyggy.services import account_types

        answers = self.check_table.answers()
        if not answers:
            return
        self.window_ref.write(
            lambda db: account_types.answer_all(db, answers), "Saved what each account is."
        )

    # -- navigation ------------------------------------------------------------------------
    def _go(self, step: int, page: int = 0) -> None:
        self.step, self.page_i = step, page
        self._show()

    def _next(self) -> None:
        if self.step == 2:
            self._save()
            self.monty.drop_coin()  # Monty gets a coin for each finished page
            if self.page_i < len(self._pages()) - 1:
                self.page_i += 1
            else:
                self.step = 3
        else:
            if self.step == 1:
                if not self.check_table.view().ok:
                    return  # every account needs an answer first
                self._save_check()
            self.step += 1
        self._show()

    def _skip(self) -> None:
        if self.step == 2:  # skip the page: its answers stay as they were
            for q in qs.page_questions(self._pages()[self.page_i][0], self.answers, self.full):
                if q.id not in ("talk",):
                    self.answers.pop(q.id, None)
        self._next()

    def _back(self) -> None:
        if self.step == 2 and self.page_i > 0:
            self.page_i -= 1
        elif self.step == 3:
            self.step, self.page_i = 2, len(self._pages()) - 1
        else:
            self.step = max(0, self.step - 1)
        self._show()

    def _length_changed(self, index: int) -> None:
        self.full = index == 1
        self.page_i = 0
        self._show()

    def _finish(self) -> None:
        self.window_ref.prefs.setValue("first_run_done", True)
        self.window_ref.prefs.setValue("view_person", "")  # finish on Together
        self.second_person = False
        self.on_done()

    # -- saving: after each page, so closing the app loses nothing ------------------------
    def _save(self) -> None:
        answers, today = dict(self.answers), _today()
        is_demo = self.window_ref.ctx.is_demo
        res_box: dict[str, Any] = {}

        def work(db: Database) -> None:
            from pyggy.services import manual
            from pyggy.services import property as property_service
            from pyggy.storage.repos import planning

            profile = planning.get_setting(db, "profile", {}) or {}
            goals = planning.get_setting(db, "goals", []) or []
            res = qs.apply_answers(answers, today, profile, goals)
            res_box["prefs"] = res.prefs
            res.profile["interview_done"] = today.isoformat()
            with db.transaction():
                planning.set_setting(db, "profile", res.profile)
                planning.set_setting(db, "goals", res.goals)
                if res.towns is not None:
                    old = {
                        f"{t.get('name', '').lower()}|{t.get('state', '').upper()}": t
                        for t in (planning.get_setting(db, "towns", []) or [])
                    }
                    planning.set_setting(
                        db,
                        "towns",
                        [
                            {**old.get(f"{t['name'].lower()}|{t['state'].upper()}", {}), **t}
                            for t in res.towns
                        ],
                    )
            known = {
                str(p.get("address") or p.get("name") or "").lower()
                for p in property_service.list_properties(db)
            }
            for addr in res.addresses:
                if addr.lower() not in known:
                    property_service.add_property(
                        db, {"name": addr, "address": addr, "kind": "home", "example": is_demo}
                    )
            if res.debt_total and not profile.get("other_debts_account") and not is_demo:
                from decimal import Decimal

                from finance_core.models import AccountKind, AccountType

                acct = manual.create_manual_account(  # their own words: something they owe
                    db,
                    "Other debts",
                    AccountType.OTHER_LIABILITY,
                    Decimal(res.debt_total),
                    kind=AccountKind.OTHER_LIABILITY,
                )
                res.profile["other_debts_account"] = acct.id
                planning.set_setting(db, "profile", res.profile)

        def done(_r: object) -> None:
            prefs = res_box.get("prefs", {})
            if "quit_polite" in prefs:
                self.window_ref.prefs.setValue("quit_polite", prefs["quit_polite"])
            if "weekly_checkin" in prefs:
                self.window_ref.prefs.setValue("weekly_checkin", prefs["weekly_checkin"])
            if "theme" in prefs:
                self.window_ref.set_theme(name=str(prefs["theme"]))
            self.window_ref.refresh(sync=False)

        self.window_ref.read(work, done)

    # -- helpers ---------------------------------------------------------------------------
    def _ask_state(self, town: str, states: list[str]) -> str | None:
        choice, ok = QInputDialog.getItem(
            self, "Which state?", f"There’s a {town} in more than one state:", states, 0, False
        )
        return choice if ok else None

    def _page_action(self, tab: str, method: str) -> None:
        getattr(self.window_ref.page_for(tab), method)()

    def _has_keys(self) -> bool:
        from pyggy.services import plaid

        try:
            env = self.window_ref.page_for("connections").current_env()  # type: ignore[attr-defined]
            return bool(plaid.has_keys(self.window_ref.ctx.secrets, env))
        except Exception:
            return False

    def _people_with_keys(self) -> int:
        from pyggy.services import plaid

        try:
            env = self.window_ref.page_for("connections").current_env()  # type: ignore[attr-defined]
            return len(plaid.people_with_keys(self.window_ref.ctx.secrets, env))
        except Exception:
            return 0

    def _joint(self, a: str, b: str, yes: bool) -> Any:
        from pyggy.services import joint

        def go() -> None:
            self.window_ref.write(
                lambda db: joint.answer(db, a, b, yes),
                "Joint: counted once." if yes else "Counted as two accounts.",
            )
            QTimer.singleShot(400, self._show)

        return go


def _today() -> Any:
    return datetime.now(UTC).astimezone().date()


def _town_suggestions(snap: AppSnapshot | None) -> list[tuple[str, str]]:
    """Town names for suggestions: every US town (Census), the bundled New Jersey list and any
    Zillow towns."""
    from pyggy import reference

    out = {(t.name, t.state or "NJ") for t in reference.nj_towns()} | set(reference.us_places())
    if snap is not None and snap.home is not None:
        for key in getattr(snap.home, "town_values", {}) or {}:
            name, _sep, state = str(key).partition("|")
            if name and state:
                out.add((name.title(), state.upper()))
    return sorted(out)
