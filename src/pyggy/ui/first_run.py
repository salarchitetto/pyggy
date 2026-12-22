"""First run (canvas "First run"): five steps and seven questions.

Plaid keys come first because banks can't be linked without them; file import and typing a
balance never need a key. Every question has a default from the linked accounts and can be
skipped. "Redo the interview" in Settings opens the same questions.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finance_core.retirement import month_to_date
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import planning
from pyggy.ui.design import tokens
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.widgets import Card, Mascot, Summary, Tile, button, label
from pyggy.viewmodels import format as fmt

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow
    from pyggy.viewmodels.snapshot import AppSnapshot

STEPS = ("Welcome", "Link accounts", "Check them", "A few questions", "Your starting picture")
SIDE = (
    "About ten minutes. You can stop at any point and pick up where you left off.",
    "Can’t find your bank? Most let you download a file, and Pyggy can read it.",
    "You can add or remove accounts whenever you like.",
    "Skip anything you’d rather not answer. You can change it all later in Settings.",
    "Everything here updates as new purchases and balances come in.",
)
WHO = ("Just me", "Me and a partner", "Us and children", "Something else")
SAVING = (
    ("A home", "Adds a goal"),
    ("Retirement", "Works out your “enough”"),
    ("A trip", "Adds a goal"),
    ("Paying off debt", "Adds a goal"),
)
EMERGENCY = (1, 3, 6, 12)
PROPERTY = (
    ("No, I rent", "Your rent counts as a bill"),
    ("The home I live in", "Adds the Property tab"),
    ("A rental or second home", "Adds the Property tab"),
    ("I’m thinking of buying", "Adds the Buy a home tab"),
)
# Question numbers, in the design's order (canvas "First run", eight questions).
Q_WHO, Q_AGE, Q_PAY, Q_PROPERTY, Q_HOUSING, Q_EMERGENCY, Q_SAVING, Q_RETIRE = range(8)
LAST_Q = Q_RETIRE


def homes_from(picks: list[str] | None) -> dict[str, bool]:
    """Which home tabs to show, from "Do you own any property?" (Settings can change it)."""
    chosen = set(picks or [])
    return {
        "property": bool(chosen & {PROPERTY[1][0], PROPERTY[2][0]}),
        "buy": PROPERTY[3][0] in chosen,
    }


def _num(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace("$", "").replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _whole(v: Decimal) -> str:
    return f"{v.quantize(Decimal(1)):,}"


@dataclass
class Question:
    title: str
    detail: str
    why: str
    kind: str  # "choice" | "multi" | "number"
    choices: tuple[tuple[str, str], ...] = ()
    pre: str = ""
    post: str = ""
    default: Any = None
    live: Callable[[Decimal], str] | None = None
    answer: Any = field(default=None)


@dataclass
class Defaults:
    take_home: Decimal = Decimal(0)
    spending: Decimal = Decimal(0)  # a month
    age: int | None = None
    housing: Decimal = Decimal(0)


def defaults_from(snapshot: AppSnapshot | None) -> Defaults:
    d = Defaults()
    if snapshot is None:
        return d
    if snapshot.planner is not None:
        d.take_home = snapshot.planner.month_take_home
    if snapshot.finances is not None:
        d.spending = snapshot.finances.runway.monthly_spending
    if snapshot.retirement is not None:
        d.age = snapshot.retirement.age
    rent = (snapshot.profile or {}).get("housing_month")
    if rent:
        d.housing = Decimal(str(rent))
    return d


def build_questions(d: Defaults, answers: dict[int, Any]) -> list[Question]:
    def take_home() -> Decimal:
        a = answers.get(Q_PAY)
        v = _num(a) if isinstance(a, str) else None
        return v if v else d.take_home

    spend = d.spending
    return [
        Question(
            "Who are you planning for?",
            "Pick the closest one.",
            "It decides whether budgets and goals are for one person or shared.",
            "choice",
            tuple((w, "") for w in WHO),
            default="Just me",
        ),
        Question(
            "How old are you?",
            "If there are two of you, use the older age.",
            "Retirement projections and the peer comparison both need an age.",
            "number",
            post="years",
            default=str(d.age) if d.age else "",
        ),
        Question(
            "Is this your usual take-home pay?",
            "Pyggy worked this out from your paychecks. Change it if it looks wrong.",
            "It sets what counts as a large purchase, and the share of pay you spend and save.",
            "number",
            pre="$",
            post="a month",
            default=_whole(d.take_home) if d.take_home else "",
            live=lambda v: (
                f"A purchase of ${_whole(v * Decimal('0.05'))} or more would "
                "count as large for you."
            ),
        ),
        Question(
            "Do you own any property?",
            "Pick all that fit. Homes, rentals and land all count.",
            "It decides which tabs you see. You can turn either one on later in Settings.",
            "multi",
            PROPERTY,
            default=["No, I rent", "I’m thinking of buying"],
        ),
        Question(
            "What do you pay for housing?",
            "Rent, or your whole house payment.",
            "The Buy a home tab compares buying against this.",
            "number",
            pre="$",
            post="a month",
            default=_whole(d.housing) if d.housing else "",
            live=lambda v: (
                f"That’s {v / take_home():.0%} of your take-home pay." if take_home() else ""
            ),
        ),
        Question(
            "How much would you keep for emergencies?",
            f"Based on what you usually spend, ${_whole(spend)} a month."
            if spend
            else "In months of your usual spending.",
            "This money is kept out of home and goal plans.",
            "choice",
            tuple(
                (f"{m} month{'s' if m > 1 else ''}", f"${_whole(spend * m)}" if spend else "")
                for m in EMERGENCY
            ),
            default="3 months",
        ),
        Question(
            "What are you saving for?",
            "Pick as many as you like.",
            "Pyggy sets up a goal for each one. You choose the amounts later.",
            "multi",
            SAVING,
            default=["Retirement"],
        ),
        Question(
            "What would you spend a year when retired?",
            "A rough guess is fine. This starts from what you spend now.",
            "Your “enough” is 25 times this. You can change both in Settings.",
            "number",
            pre="$",
            post="a year, in today’s money",
            default=_whole(spend * 12) if spend else "",
            live=lambda v: f"Your “enough” would be ${_whole(v * 25)}, est.",
        ),
    ]


def apply_answers(
    profile: dict[str, Any],
    goals: list[dict[str, Any]],
    answers: dict[int, Any],
    today: date,
    spending: Decimal,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Fold the interview answers into the stored profile and goals (pure, tested)."""
    p = dict(profile)
    who = answers.get(Q_WHO)
    if who:
        p["household"] = who
        if who == "Just me":
            p["partner"] = None
        elif not p.get("partner"):
            p["partner"] = {"name": ""}
    age = _num(str(answers.get(Q_AGE) or ""))
    if age:
        p["birth_year"] = today.year - int(age)
    th = _num(str(answers.get(Q_PAY) or ""))
    if th:
        p["take_home_month"] = str(th)
    if answers.get(Q_PROPERTY) is not None:
        p["homes"] = homes_from(answers.get(Q_PROPERTY))
    housing = _num(str(answers.get(Q_HOUSING) or ""))
    if housing is not None and answers.get(Q_HOUSING):
        p["housing_month"] = str(housing)
    months = answers.get(Q_EMERGENCY)
    out = [dict(g) for g in goals]
    ids = {g.get("id") for g in out}
    if months:
        n = int(str(months).split()[0])
        p["emergency_months"] = n
        target = str((spending * n).quantize(Decimal(1))) if spending else "0"
        if "emergency" in ids:
            for g in out:
                if g.get("id") == "emergency" and spending:
                    g["target"] = target
        elif spending:
            out.append(
                {
                    "id": "emergency",
                    "name": "Emergency fund",
                    "saved": "0",
                    "target": target,
                    "monthly": "0",
                }
            )
    for pick in answers.get(Q_SAVING) or []:
        gid = {"A home": "down-payment", "A trip": "trip", "Paying off debt": "debt"}.get(pick)
        name = {"A home": "Down payment", "A trip": "Trip", "Paying off debt": "Pay off debt"}
        if gid and gid not in ids:
            out.append({"id": gid, "name": name[pick], "saved": "0", "target": "0", "monthly": "0"})
            ids.add(gid)
    retire = _num(str(answers.get(Q_RETIRE) or ""))
    if retire:
        p["retirement_spending_goal"] = str(retire)
    p["interview_done"] = today.isoformat()
    return p, out


class StepList(QListWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("nav")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for i, title in enumerate(STEPS):
            self.addItem(QListWidgetItem(f"{i + 1}   {title}"))

    def show_step(self, step: int) -> None:
        for i in range(self.count()):
            mark = "✓" if i < step else str(i + 1)
            self.item(i).setText(f"{mark}   {STEPS[i]}")
        self.setCurrentRow(step)


class FirstRunDialog(QDialog):
    def __init__(self, window: MainWindow, start_step: int = 0) -> None:
        super().__init__(window)
        self.window_ref = window
        self.setWindowTitle("Set up Pyggy")
        self.resize(window.size())
        self.step = start_step
        self.qi = 0
        self.answers: dict[int, Any] = {}
        self.snapshot: AppSnapshot | None = window.snapshot
        self.defaults = defaults_from(self.snapshot)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(260)
        sl = QVBoxLayout(side)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(10, 0, 0, 10)
        brand_row.setSpacing(6)
        brand_row.addWidget(Mascot(30, head=True))
        brand = QLabel("Pyggy")
        brand.setObjectName("brand")
        brand_row.addWidget(brand)
        brand_row.addStretch()
        sl.addLayout(brand_row)
        self.steps = StepList()
        sl.addWidget(self.steps, 1)
        self.side_note = label("", muted=True, wrap=True)
        sl.addWidget(self.side_note)
        outer.addWidget(side)
        main = QVBoxLayout()
        main.setContentsMargins(24, 24, 24, 16)
        self.pages = QStackedWidget()
        main.addWidget(self.pages, 1)
        foot = QHBoxLayout()
        self.back_btn = button("Back", self._back)
        self.restore_btn = button("Restore a backup", self._restore)
        self.sample_btn = button("Try it with sample data", self._sample)
        self.skip_btn = button("Skip", self._skip)
        self.next_btn = button("Get started", self._next, kind="primary")
        foot.addWidget(self.back_btn)
        foot.addWidget(self.restore_btn)
        foot.addWidget(self.sample_btn)
        foot.addStretch()
        foot.addWidget(self.skip_btn)
        foot.addWidget(self.next_btn)
        main.addLayout(foot)
        outer.addLayout(main, 1)
        self.pages.addWidget(self._welcome())
        self.pages.addWidget(self._link())
        self.pages.addWidget(self._check())
        self.question_page = QWidget()
        self.question_layout = QVBoxLayout(self.question_page)
        self.pages.addWidget(self.question_page)
        self.done_page = QWidget()
        self.done_layout = QVBoxLayout(self.done_page)
        self.pages.addWidget(self.done_page)
        window.snapshot_listeners.append(self._on_snapshot)
        self.finished.connect(lambda _r: self._detach())
        self._show()

    def _detach(self) -> None:
        if self._on_snapshot in self.window_ref.snapshot_listeners:
            self.window_ref.snapshot_listeners.remove(self._on_snapshot)

    def _on_snapshot(self, snapshot: AppSnapshot) -> None:
        self.snapshot = snapshot
        self.defaults = defaults_from(snapshot)
        if self.step in (1, 2, 4):
            self._show()

    # -- step pages ------------------------------------------------------------------
    def _heading(self, lay: QVBoxLayout, title: str, text: str) -> None:
        t = QLabel(title)
        t.setObjectName("tabTitle")
        lay.addWidget(t)
        lay.addWidget(label(text, wrap=True))

    def _welcome(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        words = QVBoxLayout()
        self._heading(
            words,
            "See where your money stands, in a few minutes a week",
            "Pyggy brings your accounts together on this computer and tells you what "
            "changed, in plain words. Monty here keeps count.",
        )
        words.setAlignment(Qt.AlignmentFlag.AlignTop)
        top.addLayout(words, 1)
        top.addWidget(Mascot(130), 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)
        row = QHBoxLayout()
        for title, text in (
            (
                "It stays here",
                "Everything is stored on this computer. There’s no Pyggy account to create.",
            ),
            ("It can only look", "Pyggy reads balances and purchases. It can’t move money."),
            ("It shows its math", "Every estimate is marked, and you can change what’s behind it."),
        ):
            c = Card(title)
            c.body.addWidget(label(text, wrap=True))
            c.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            row.addWidget(c, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(row)
        look = Card("Pick a look")
        lrow = QHBoxLayout()
        self.mode = QComboBox()
        for text, value in (("Light", "light"), ("Dark", "dark"), ("Match computer", "system")):
            self.mode.addItem(text, value)
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.window_ref.theme_mode())))
        self.scheme = QComboBox()
        for name in tokens.theme_names():
            self.scheme.addItem(name.title(), name)
        self.scheme.setCurrentIndex(max(0, self.scheme.findData(self.window_ref.theme_choice())))
        self.mode.currentIndexChanged.connect(
            lambda: self.window_ref.set_theme(mode=str(self.mode.currentData()))
        )
        self.scheme.currentIndexChanged.connect(
            lambda: self.window_ref.set_theme(name=str(self.scheme.currentData()))
        )
        lrow.addWidget(self.mode)
        lrow.addWidget(self.scheme)
        lrow.addStretch()
        look.body.addLayout(lrow)
        look.body.addWidget(label("You can change this later in Settings.", muted=True))
        look.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay.addWidget(look)
        lay.addStretch()
        return w

    def _link(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self._heading(
            lay,
            "Link your accounts",
            "Start with the one your pay goes into. You "
            "sign in on your bank’s own page, so Pyggy never sees your password.",
        )
        self.keys_card = Card("First, add your Plaid keys")
        self.keys_card.body.addWidget(
            label(
                "Plaid is the service that talks to your bank. Its free plan covers 10 banks. You "
                "only do this once.",
                wrap=True,
            )
        )
        krow = QHBoxLayout()
        self.k1 = QLineEdit()
        self.k1.setPlaceholderText("Client ID")
        self.k2 = QLineEdit()
        self.k2.setPlaceholderText("Secret")
        self.k2.setEchoMode(QLineEdit.EchoMode.Password)
        krow.addWidget(self.k1)
        krow.addWidget(self.k2)
        krow.addWidget(button("Save keys", self._save_keys, kind="primary"))
        self.keys_card.body.addLayout(krow)
        self.keys_card.body.addWidget(
            label(
                "Get free keys at dashboard.plaid.com (you sign up yourself; Pyggy runs no "
                "server).",
                muted=True,
                wrap=True,
            )
        )
        lay.addWidget(self.keys_card)
        self.keys_ok = label("✓ Plaid keys saved on this computer")
        lay.addWidget(self.keys_ok)
        actions = Card("Add accounts")
        arow = QHBoxLayout()
        self.link_btn = button("Link a bank", self._link_bank, kind="primary")
        arow.addWidget(self.link_btn)
        arow.addWidget(
            button("Import a file", lambda: self._page_action("accounts", "import_transactions"))
        )
        arow.addWidget(
            button("Type in a balance", lambda: self._page_action("accounts", "add_manual"))
        )
        arow.addStretch()
        actions.body.addLayout(arow)
        self.linked = label("", wrap=True)
        actions.body.addWidget(self.linked)
        lay.addWidget(actions)
        lay.addStretch()
        return w

    def _check(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self._heading(lay, "Is this everything?", "Turn off anything you don’t want counted.")
        self.check_table = make_table(["Account", "Type", "Balance", "Count it"])
        lay.addWidget(self.check_table)
        self.nw_so_far = label("")
        lay.addWidget(self.nw_so_far)
        lay.addStretch()
        return w

    # -- rendering ---------------------------------------------------------------------
    def _show(self) -> None:
        self.steps.show_step(self.step)
        self.side_note.setText(SIDE[self.step])
        self.pages.setCurrentIndex(self.step)
        self.back_btn.setVisible(self.step > 0)
        self.restore_btn.setVisible(self.step == 0)
        self.sample_btn.setVisible(self.step == 0)
        self.skip_btn.setVisible(self.step == 3)
        self.next_btn.setText(
            ("Get started", "Next", "Looks right", "Next", "Open Pyggy")[self.step]
        )
        if self.step == 1:
            self._show_link()
        elif self.step == 2:
            self._show_check()
        elif self.step == 3:
            self._show_question()
        elif self.step == 4:
            self._show_done()

    def _env(self) -> Any:
        return self.window_ref.page_for("connections").current_env()  # type: ignore[attr-defined]

    def _has_keys(self) -> bool:
        from pyggy.services import plaid

        try:
            env = self._env()
            return plaid.has_keys(self.window_ref.ctx.secrets, env)
        except Exception:
            return False

    def _show_link(self) -> None:
        demo = self.window_ref.ctx.is_demo
        has = demo or self._has_keys()
        self.keys_card.setVisible(not has)
        self.keys_ok.setVisible(has and not demo)
        self.link_btn.setEnabled(has and not demo)
        accts = list(self.snapshot.accounts) if self.snapshot else []
        self.linked.setText(
            "\n".join(f"✓ {a.account.name} ({a.account.institution})" for a in accts)
            or "No accounts yet."
        )

    def _show_check(self) -> None:
        rows = list(self.snapshot.accounts) if self.snapshot else []
        hide = self.window_ref.ui_state.hide_amounts
        self.check_table.setRowCount(len(rows))
        for r, a in enumerate(rows):
            bal = a.balance
            if bal is not None and a.account.is_liability:
                bal = -bal
            self.check_table.setItem(r, 0, _item(a.account.name, False))
            self.check_table.setItem(r, 1, _item(a.type_label, False))
            self.check_table.setItem(
                r, 2, _item(fmt.money(bal, hidden=hide) if bal is not None else "–")
            )
            box = QCheckBox()
            box.setChecked(a.account.include_in_net_worth)
            box.toggled.connect(lambda on, acct=a.account: self._count(acct, on))
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(8, 0, 0, 0)
            hl.addWidget(box)
            self.check_table.setCellWidget(r, 3, holder)
            self.check_table.setItem(r, 3, QTableWidgetItem(""))
        _fit(self.check_table, len(rows), stretch=0)
        if self.snapshot:
            self.nw_so_far.setText(
                "Net worth so far: " + fmt.money(self.snapshot.net_worth.total, hidden=hide)
            )

    def _count(self, account: Any, on: bool) -> None:
        updated = replace(account, include_in_net_worth=on)
        self.window_ref.write(
            lambda db: account_repo.upsert_account(db, updated, keep_user_fields=False),
            f"{account.name} is {'now' if on else 'no longer'} counted.",
        )

    def _show_question(self) -> None:
        while self.question_layout.count():
            item = self.question_layout.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
            elif item is not None and item.layout() is not None:
                _clear(item.layout())
        qs = build_questions(self.defaults, self.answers)
        q = qs[self.qi]
        lay = self.question_layout
        lay.addWidget(label(f"Question {self.qi + 1} of {len(qs)}", muted=True))
        self._heading(lay, q.title, q.detail)
        current = self.answers.get(self.qi, q.default)
        if q.kind in ("choice", "multi"):
            group = QButtonGroup(self.question_page)
            group.setExclusive(q.kind == "choice")
            for text, sub in q.choices:
                b: QPushButton | QRadioButton | QCheckBox
                b = (
                    QRadioButton(f"{text}   {sub}".strip())
                    if q.kind == "choice"
                    else QCheckBox(f"{text}   {sub}".strip())
                )
                b.setProperty("answer", text)
                chosen = (text == current) if q.kind == "choice" else (text in (current or []))
                b.setChecked(chosen)
                group.addButton(b)
                lay.addWidget(b)
            group.buttonToggled.connect(lambda _b, _on, g=group, k=q.kind: self._choice(g, k))
        else:
            row = QHBoxLayout()
            if q.pre:
                row.addWidget(QLabel(q.pre))
            edit = QLineEdit(str(current or ""))
            edit.setMaximumWidth(200)
            row.addWidget(edit)
            row.addWidget(QLabel(q.post))
            row.addStretch()
            lay.addLayout(row)
            live = label("", muted=True)
            lay.addWidget(live)

            def changed(text: str, q: Question = q, live: QLabel = live) -> None:
                self.answers[self.qi] = text
                v = _num(text)
                live.setText(q.live(v) if q.live and v else "")

            edit.textChanged.connect(changed)
            changed(edit.text())
            edit.setFocus()
        why = Card("Why Pyggy asks")
        why.body.addWidget(label(q.why, wrap=True))
        lay.addWidget(why)
        lay.addStretch()
        if self.qi not in self.answers and q.kind != "number":
            self.answers[self.qi] = q.default

    def _choice(self, group: QButtonGroup, kind: str) -> None:
        picked = [str(b.property("answer")) for b in group.buttons() if b.isChecked()]
        self.answers[self.qi] = picked if kind == "multi" else (picked[0] if picked else None)

    def _show_done(self) -> None:
        _clear(self.done_layout)
        s = self.snapshot
        if s is None:
            return
        hide = self.window_ref.ui_state.hide_amounts
        lay = self.done_layout
        t = QLabel("Here’s your starting picture")
        t.setObjectName("tabTitle")
        lay.addWidget(t)
        runway = s.finances.runway.months if s.finances else None
        nw = s.net_worth.total
        line = f"You’re worth {fmt.money(nw, hidden=hide)}"
        line += (
            f", and your cash would last {runway:.1f} months, est." if runway is not None else "."
        )
        summary = Summary()
        summary.setText(line)
        lay.addWidget(summary)
        tiles = QHBoxLayout()
        when = fmt.when_short(s.generated_at, s.generated_at, comma=True)
        t1 = Tile("hero", "Net worth", lead=True)
        t1.set(fmt.money(nw, hidden=hide), f"{len(s.accounts)} accounts", when, hidden=hide)
        t2 = Tile("butter", "Cash runway")
        t2.set(
            f"{runway:.1f} mo" if runway is not None else "–",
            "of usual spending",
            when,
            estimate=True,
        )
        t3 = Tile("sky", "“Enough”")
        year = "–"
        if s.retirement is not None:
            r = s.retirement
            o = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
            if o.reach_mid is not None:
                year = str(month_to_date(r.today, o.reach_mid).year)
        t3.set(year, "at your current pace", when, estimate=True)
        for tile in (t1, t2, t3):
            tiles.addWidget(tile)
        lay.addLayout(tiles)
        todo = Card("Good first things to do")
        for text, tab in (
            ("Check the budget Pyggy drafted", "this-month"),
            (f"Check {len(s.review)} purchases Pyggy guessed the category for", "where-it-went"),
            ("Enter what you paid for your funds, so gains can be worked out", "investments"),
        ):
            row = QHBoxLayout()
            row.addWidget(label(text))
            row.addStretch()
            row.addWidget(button("Open", partial(self._open_tab, tab)))
            todo.body.addLayout(row)
        lay.addWidget(todo)
        lay.addStretch()

    def _open_tab(self, tab: str) -> None:
        self.accept()
        self.window_ref.go_to(tab)

    # -- actions -----------------------------------------------------------------------
    def _page_action(self, tab: str, method: str) -> None:
        getattr(self.window_ref.page_for(tab), method)()

    def _link_bank(self) -> None:
        self._page_action("connections", "link_bank")

    def _save_keys(self) -> None:
        from pyggy.connectors.plaid.client import Credentials
        from pyggy.services import plaid

        cid, secret = self.k1.text().strip(), self.k2.text().strip()
        if not cid or not secret:
            self.window_ref.notify("Enter both the client ID and the secret.")
            return
        secrets = self.window_ref.ctx.secrets
        env = self._env()

        def work(_db: Database) -> str:
            plaid.test_keys(plaid.default_client_factory(), Credentials(cid, secret, env))
            plaid.save_keys(secrets, cid, secret, env)
            return "Plaid keys saved on this computer."

        def done(msg: str) -> None:
            self.k1.clear()
            self.k2.clear()
            self.window_ref.notify(msg)
            self._show()

        self.window_ref.read(work, done)

    def _restore(self) -> None:
        self._page_action("settings", "restore")

    def _sample(self) -> None:
        self.window_ref.notify("Restart Pyggy with --demo (or choose sample data at start).")

    def _skip(self) -> None:
        self.answers.pop(self.qi, None)
        self.answers[self.qi] = None
        self._advance()

    def _next(self) -> None:
        if self.step == 4:
            self.accept()
            return
        self._advance()

    def _advance(self) -> None:
        if self.step == 3 and self.qi < LAST_Q:
            self.qi += 1
        else:
            if self.step == 3:
                self._save_answers()
            self.step = min(4, self.step + 1)
            self.qi = 0
        self._show()

    def _back(self) -> None:
        if self.step == 3 and self.qi > 0:
            self.qi -= 1
        else:
            self.step = max(0, self.step - 1)
            self.qi = LAST_Q if self.step == 3 else 0
        self._show()

    def _save_answers(self) -> None:
        answers = {k: v for k, v in self.answers.items() if v not in (None, "")}
        spending = self.defaults.spending
        today = (
            self.snapshot.planner.today
            if self.snapshot and self.snapshot.planner
            else datetime.now(UTC).date()
        )

        def work(db: Database) -> None:
            profile = planning.get_setting(db, "profile", {}) or {}
            goals = planning.get_setting(db, "goals", []) or []
            p, g = apply_answers(profile, goals, answers, today, spending)
            with db.transaction():
                planning.set_setting(db, "profile", p)
                planning.set_setting(db, "goals", g)

        self.window_ref.write(work, "Your answers are saved.")
        self.window_ref.prefs.setValue("first_run_done", True)


def _clear(layout: Any) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())
