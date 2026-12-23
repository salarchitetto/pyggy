"""The Assistant tab (canvas "Assistant"): questions about your own money, answered from
Pyggy's figures by a model running on this computer.

- The conversation column is at most 800 wide and centred. Beside it, "What it's using" shows
  the figures behind the latest answer and the what-if that's running; under 1250 wide it
  closes, and a button opens it over the top.
- An answer: one to three sentences (any sentence with a number Pyggy didn't supply is left
  out), then Pyggy's pieces (scenario card, Compare, a proposed change), then the model's view,
  then "Looked at {n} things".
- While it works: Monty thinking, the steps as they really finish, the time so far and the usual
  time on this computer, Stop and "Show just the figures". On a problem the question stays in
  the box, and it says nothing left this computer.

``ChatView`` is the whole conversation; the tab and the "Ask about this" panel both use it.
"""

from __future__ import annotations

import functools
import html
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from pyggy.assistant import answers, session
from pyggy.assistant.clients import AssistantError
from pyggy.assistant.providers import provider
from pyggy.assistant.suggest import suggestions
from pyggy.assistant.tools import Context
from pyggy.ui.assistant_widgets import (
    ChangeCard,
    CompareWidget,
    ScenarioCard,
    ThinkingWidget,
    ViewBlock,
    model_name,
    proposals_in,
    whatif_args,
)
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, button, label
from pyggy.viewmodels import format as fmt

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow
    from pyggy.viewmodels.snapshot import AppSnapshot

COLUMN = 800
PANEL_BELOW = 1250
TAB_IDS = {
    "Finances": "finances",
    "This month": "this-month",
    "Where it went": "where-it-went",
    "Retirement": "retirement",
    "When to quit": "quit",
    "Investments": "investments",
    "Accounts": "accounts",
    "Goals": "goals",
    "Buy a home": "home",
}
SUMMARY = (
    "The assistant runs on this computer, so nothing you ask leaves it. It can’t move money or "
    "change anything."
)


# -- running a question off the UI thread ----------------------------------------------------
class _Signals(QObject):
    step = Signal(object)
    done = Signal(object)
    failed = Signal(str, bool)  # message, stopped


class _Ask(QRunnable):
    def __init__(self, conv: session.Conversation, question: str, ctx: Context) -> None:
        super().__init__()
        self.conv, self.question, self.ctx = conv, question, ctx
        self.signals = _Signals()
        self.stop = threading.Event()

    def run(self) -> None:
        try:
            answer = self.conv.ask(
                self.question, self.ctx, progress=self.signals.step.emit, stop=self.stop.is_set
            )
        except session.Stopped:
            self.signals.failed.emit("Stopped.", True)
        except AssistantError as exc:
            self.signals.failed.emit(str(exc), False)
        except Exception as exc:  # never let the assistant take the window down
            self.signals.failed.emit(f"Something went wrong: {type(exc).__name__}.", False)
        else:
            self.signals.done.emit(answer)


@dataclass
class _Pending:
    question: str
    task: _Ask
    thinking: ThinkingWidget
    lookups: list[dict[str, Any]] = field(default_factory=list)
    figures_only: bool = False


def _clear(layout: QVBoxLayout | QHBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)  # gone from view at once, not at the next event loop turn
            w.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())  # type: ignore[arg-type]


class ChatView(QWidget):
    """One conversation: messages, the input box, and the setup / empty states."""

    figures_changed = Signal(object)  # the latest answer's lookups, for "What it's using"

    def __init__(
        self, window: MainWindow, tab_id: str = "assistant", compact: bool = False
    ) -> None:
        super().__init__()
        self.window_ref, self.tab_id, self.compact = window, tab_id, compact
        self.snapshot: AppSnapshot | None = None
        self.amounts_hidden = False
        self.conv: session.Conversation | None = None
        self.chat_id: str | None = None
        self.pending: _Pending | None = None
        self.answered = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroller = QScrollArea()
        self.scroller.setWidgetResizable(True)
        self.scroller.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        self.column = QWidget()
        self.column.setMaximumWidth(COLUMN)
        self.messages = QVBoxLayout(self.column)
        self.messages.setSpacing(12)
        self.messages.addStretch()
        hl.addStretch()
        hl.addWidget(self.column, 100)
        hl.addStretch()
        self.scroller.setWidget(holder)
        outer.addWidget(self.scroller, 1)

        box = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask about your money")
        self.input.returnPressed.connect(self._ask_clicked)
        self.ask_button = button("Ask", self._ask_clicked, kind="primary")
        box.addWidget(self.input, 1)
        box.addWidget(self.ask_button)
        outer.addLayout(box)
        outer.addWidget(
            label(
                "Pyggy works out the figures. The model writes the words, and can be wrong.",
                muted=True,
            )
        )

    # -- state ------------------------------------------------------------------------
    def settings(self) -> session.AssistantSettings:
        raw = self.snapshot.assistant if self.snapshot else {}
        return session.AssistantSettings.from_raw(raw)

    def show_snapshot(self, snapshot: AppSnapshot, hide: bool) -> None:
        first = self.snapshot is None
        self.snapshot, self.amounts_hidden = snapshot, hide
        if first or (self.answered == 0 and self.pending is None):
            self.show_start()

    def show_start(self) -> None:
        _clear(self.messages)
        self.messages.addStretch()
        s = self.settings()
        if not s.model:
            self._setup_card()
        else:
            self._empty_state()

    def new_chat(self) -> None:
        if self.pending is not None:
            return
        self.conv, self.chat_id, self.answered = None, None, 0
        self.show_start()

    def _add(self, widget: QWidget) -> None:
        self.messages.insertWidget(self.messages.count() - 1, widget)
        QTimer.singleShot(50, self, self._to_bottom)  # dropped if this view is gone

    def _to_bottom(self) -> None:
        bar = self.scroller.verticalScrollBar()
        bar.setValue(bar.maximum())

    # -- empty and setup states -------------------------------------------------------
    def _empty_state(self) -> None:
        from pyggy.ui.monty import Monty

        box = QWidget()
        lay = QVBoxLayout(box)
        monty = Monty(96 if self.compact else 140)
        lay.addWidget(monty, 0, Qt.AlignmentFlag.AlignHCenter)
        title = label("What would you like to know?", "pageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)
        sub = label("Answers come from the figures on your tabs.", muted=True)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(sub)
        tabs = [s.id for s in self.window_ref.visible_specs()]
        for sug in suggestions(self.snapshot, self.amounts_hidden, tabs) if self.snapshot else []:
            b = QPushButton(f"{sug.question}\n{sug.figure}")
            b.setProperty("kind", "suggestion")
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _c=False, q=sug.question: self.ask(q))
            lay.addWidget(b)
        self._add(box)

    def _setup_card(self) -> None:
        card = Card("Where should the assistant run?")
        card.body.addWidget(label("You can change this any time in Settings.", muted=True))
        card.body.addWidget(
            label(
                "Built in: Pyggy downloads one model (about 4 GB) and runs it itself. Not "
                "available in this version yet.",
                wrap=True,
                muted=True,
            )
        )
        self.found = QVBoxLayout()
        card.body.addLayout(self.found)
        self.found.addWidget(label("Looking for Ollama and LM Studio…", muted=True))
        card.body.addWidget(
            label(
                "Can: answer questions about your money and run what-ifs. Leaves this computer: "
                "nothing.",
                wrap=True,
                muted=True,
            )
        )
        card.body.addWidget(button("Look for models again", self._look, kind="link"))
        self._add(card)
        self._look()

    def _look(self) -> None:
        def task() -> dict[str, list[str]]:
            return session.find_local()

        self.window_ref.background.run(task, self._found, lambda _m, _d: None)

    def _found(self, found: dict[str, list[str]]) -> None:
        if not hasattr(self, "found"):
            return
        try:
            _clear(self.found)
        except RuntimeError:
            return  # the setup card is gone
        if not found:
            self.found.addWidget(
                label(
                    "Ollama and LM Studio aren’t open. Open one with a model downloaded, then "
                    "look again.",
                    wrap=True,
                )
            )
            return
        for pid, models in found.items():
            p = provider(pid)
            self.found.addWidget(
                label(f"{p.label} is running: {len(models)} models found.", "cardTitle")
            )
            for m in models[:8]:
                row = QHBoxLayout()
                row.addWidget(label(m))
                row.addStretch()
                row.addWidget(button("Use this one", functools.partial(self._use, pid, m)))
                self.found.addLayout(row)

    def _use(self, pid: str, model: str) -> None:
        def work(db: Any) -> None:
            s = session.load_settings(db)
            session.save_settings(
                db, session.AssistantSettings(True, pid, model, s.single_purchases, s.keep_chats)
            )

        self.window_ref.write(work, f"The assistant now uses {model_name(model)}.")

    # -- asking -----------------------------------------------------------------------
    def _ask_clicked(self) -> None:
        self.ask(self.input.text())

    def ask(self, question: str) -> None:
        question = question.strip()
        if not question or self.pending is not None or self.snapshot is None:
            return
        s = self.settings()
        if not s.model:
            self.window_ref.notify("Choose a model first.")
            return
        if self.answered == 0:
            _clear(self.messages)
            self.messages.addStretch()
        snap = self.window_ref.snapshot_for(self.tab_id)
        if self.conv is None:
            p = provider(s.provider)
            self.conv = session.Conversation(
                p, s.model, session.make_client(p), s, names=session.names_for(snap.profile)
            )
        self._add(_Bubble(question))
        ctx = Context(snap, current_plan(self.window_ref, snap), gains_tax(snap))
        task = _Ask(self.conv, question, ctx)
        thinking = ThinkingWidget(
            question, usual_time(self.window_ref, s.model), self.stop, self.figures_only
        )
        self._add(thinking)
        self.pending = _Pending(question, task, thinking)
        task.signals.step.connect(self._step)
        task.signals.done.connect(self._done)
        task.signals.failed.connect(self._failed)
        self.input.clear()
        self.ask_button.setEnabled(False)
        QThreadPool.globalInstance().start(task)

    def stop(self) -> None:
        if self.pending is not None:
            self.pending.task.stop.set()

    def figures_only(self) -> None:
        if self.pending is not None:
            self.pending.figures_only = True
            self.pending.task.stop.set()

    def _step(self, step: session.Step) -> None:
        if self.pending is None:
            return
        self.pending.thinking.add_step(step.label)
        if step.lookup is not None:
            self.pending.lookups.append(step.lookup)

    def _finish(self) -> _Pending | None:
        p, self.pending = self.pending, None
        if p is not None:
            p.thinking.stop()
            p.thinking.hide()
            p.thinking.setParent(None)
            p.thinking.deleteLater()
        self.ask_button.setEnabled(True)
        return p

    def _done(self, answer: session.Answer) -> None:
        p = self._finish()
        if p is None or self.snapshot is None:
            return
        record_time(self.window_ref, answer.model, answer.seconds)
        today = self.snapshot.generated_at.astimezone().date()
        shaped = answers.shape(answer.text, answer.lookups, p.question, today)
        data = {
            "sentences": [{"text": x.text, "tabs": list(x.tabs)} for x in shaped.sentences],
            "view": shaped.view,
            "dropped": len(shaped.dropped),
            "lookups": json.loads(json.dumps(list(answer.lookups), default=str)),
            "steps": [x.label for x in answer.steps],
            "as_of": self.snapshot.generated_at.isoformat(),
            "who": self.window_ref.view_person(),
        }
        self._show_answer(p.question, data, answer.model, live=True, lookups=list(answer.lookups))
        self._save(p.question, data, answer.model)

    def _failed(self, message: str, stopped: bool) -> None:
        p = self._finish()
        if p is None:
            return
        if stopped and p.figures_only and p.lookups and self.snapshot is not None:
            data = {
                "sentences": [],
                "view": "",
                "dropped": 0,
                "lookups": json.loads(json.dumps(p.lookups, default=str)),
                "steps": [],
                "as_of": self.snapshot.generated_at.isoformat(),
                "who": self.window_ref.view_person(),
            }
            self._show_answer(p.question, data, self.settings().model, live=True, lookups=p.lookups)
            return
        self.input.setText(p.question)  # the question stays in the box
        card = Card("Stopped" if stopped else "The assistant couldn’t answer")
        card.body.addWidget(label(message, wrap=True))
        card.body.addWidget(label("Nothing left this computer.", muted=True))
        if not stopped:
            card.body.addWidget(
                button(
                    "Choose another model",
                    lambda: self.window_ref.open_sub("assistant-settings"),
                    kind="link",
                )
            )
        self._add(card)

    def _show_answer(
        self,
        question: str,
        data: dict[str, Any],
        model: str,
        *,
        live: bool,
        lookups: list[dict[str, Any]] | None = None,
    ) -> None:
        if self.snapshot is None:
            return
        self.answered += 1
        widget = AnswerView(
            self, question, data, model, live=live, lookups=lookups or data.get("lookups", [])
        )
        self._add(widget)
        self.figures_changed.emit(lookups or data.get("lookups", []))

    def _save(self, question: str, data: dict[str, Any], model: str) -> None:
        if self.settings().keep_chats == "until quit" and self.window_ref.ctx.is_demo:
            return
        chat_id = self.chat_id
        who = self.window_ref.view_person()

        def work(db: Any) -> str:
            from pyggy.storage.repos import chats

            cid = chat_id or chats.new_chat(db, question)
            chats.add_message(db, cid, "user", question, None, who, model)
            chats.add_message(db, cid, "assistant", "", data, who, model)
            return cid

        def done(cid: str) -> None:
            self.chat_id = cid

        self.window_ref.read(work, done)

    # -- past chats -------------------------------------------------------------------
    def open_chat(self, chat_id: str) -> None:
        def work(db: Any) -> list[Any]:
            from pyggy.storage.repos import chats

            return chats.messages(db, chat_id)

        def done(msgs: list[Any]) -> None:
            _clear(self.messages)
            self.messages.addStretch()
            self.conv, self.chat_id, self.answered = None, chat_id, 0
            question = ""
            for m in msgs:
                if m.role == "user":
                    question = m.text
                    self._add(_Bubble(m.text))
                elif m.answer is not None:
                    self._show_answer(question, m.answer, m.model, live=False)

        self.window_ref.read(work, done)

    def apply_change(self, proposal: dict[str, Any]) -> None:
        if proposal.get("kind") != "budget":
            return
        category, new = str(proposal["category"]), str(proposal["new"])

        def work(db: Any) -> None:
            from pyggy.storage.repos import planning

            budgets = dict(planning.get_setting(db, "budgets", {}) or {})
            budgets[category] = new
            planning.set_setting(db, "budgets", budgets)

        self.window_ref.write(work, f"{category} budget changed.")


class _Bubble(QWidget):
    def __init__(self, text: str) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.addStretch()
        bubble = label(text, wrap=True)
        bubble.setProperty("bubble", True)
        bubble.setMaximumWidth(560)
        lay.addWidget(bubble)


class AnswerView(QWidget):
    """One answer: sentences (with "from {tab} \u203a"), Pyggy's pieces, the model's view, and
    "Looked at {n} things". Old answers keep the figures and date they had."""

    def __init__(
        self,
        chat: ChatView,
        question: str,
        data: dict[str, Any],
        model: str,
        *,
        live: bool,
        lookups: list[dict[str, Any]],
    ) -> None:
        super().__init__()
        from pyggy.ui.monty import Monty

        self.chat = chat
        win, snap, hide = chat.window_ref, chat.snapshot, chat.amounts_hidden
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = Monty(28, head=True)  # only his head beside answers
        lay.addWidget(head, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        lay.addLayout(col, 1)
        who = data.get("who")
        names = fmt.first_names(snap.profile) if snap else {}
        about = names.get(who, "") if who else ("Together" if snap and snap.two_people else "")
        when = data.get("as_of", "")
        stamp = model_name(model) + (f" · for {about}" if about else "")
        if not live and when:
            stamp += f" · figures from {_short(when)}"
        col.addWidget(label(stamp, muted=True))
        parts = []
        for s in data.get("sentences", []):
            links = " ".join(
                f'<a href="{TAB_IDS.get(t, "")}">from {html.escape(t)} \u203a</a>'
                for t in s.get("tabs", [])
                if TAB_IDS.get(t)
            )
            parts.append(html.escape(s["text"]) + (f" <small>{links}</small>" if links else ""))
        if parts:
            text = label(" ".join(parts), wrap=True)
            text.setTextFormat(Qt.TextFormat.RichText)
            text.setOpenExternalLinks(False)
            text.linkActivated.connect(win.go_to)
            col.addWidget(text)
        elif lookups:
            col.addWidget(label("Here are Pyggy’s figures.", wrap=True))
        else:
            col.addWidget(
                label(
                    "The model’s answer had figures Pyggy couldn’t check, so it isn’t shown. Try "
                    "asking again.",
                    wrap=True,
                )
            )
        if snap is not None and live:
            plan, tax = current_plan(win, snap), gains_tax(snap)
            for w in whatif_args(lookups)[-1:]:
                col.addWidget(
                    ScenarioCard(
                        snap,
                        w,
                        plan=plan,
                        gains_tax=tax,
                        hide=hide,
                        open_in_retirement=lambda t, d, m: open_in_retirement(win, t, d, m),
                        compact=chat.compact,
                    )
                )
                if w.sell and w.sell_share:
                    col.addWidget(CompareWidget(snap, w, plan=plan, gains_tax=tax, hide=hide))
            for prop in proposals_in(lookups):
                col.addWidget(ChangeCard(prop, hide, chat.apply_change))
        elif lookups:
            col.addWidget(_stored_whatif(lookups, hide))
        view = data.get("view") or ""
        if view:
            col.addWidget(ViewBlock(model, view))
        steps = data.get("steps") or []
        n = len([x for x in steps if x.startswith("Looked at")])
        if n:
            more = label(
                f"Looked at {n} {'thing' if n == 1 else 'things'}: "
                + ", ".join(
                    x.removeprefix("Looked at ") for x in steps if x.startswith("Looked at")
                ),
                muted=True,
                wrap=True,
            )
            col.addWidget(more)
        if not live:
            col.addWidget(
                button("Ask again with today’s figures", lambda: chat.ask(question), kind="link")
            )


def _stored_whatif(lookups: list[dict[str, Any]], hide: bool) -> QWidget:
    """An old answer's what-if, with the figures it had (not recomputed)."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    for lk in lookups:
        r = lk.get("result") or {}
        if lk.get("tool") != "what_if" or "rows" not in r:
            continue
        card = Card(str(r.get("title", "What-if")))
        for row in r["rows"]:
            now, after = _plain(row.get("now"), hide), _plain(row.get("after"), hide)
            card.body.addWidget(label(f"{row['row']}: {now} → {after}"))
        lay.addWidget(card)
    return box


def _plain(v: Any, hide: bool) -> str:
    if isinstance(v, dict):
        return f"{v.get('company')} {v.get('share_pct')}%"
    if isinstance(v, int | float):
        return fmt.money(Decimal(str(v)), hidden=hide)
    return str(v) if v is not None else "–"


def _short(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso).astimezone()
    except ValueError:
        return iso
    return f"{d:%b} {d.day}"


# -- helpers shared with "Ask about this" -----------------------------------------------------
def current_plan(window: Any, snapshot: Any) -> Any:
    """The plan Retirement and When to quit are showing: their sliders and ticks."""
    from pyggy.ui.pages.common import plan_extras
    from pyggy.viewmodels.whatif import Plan

    r = snapshot.retirement
    if r is None:
        return None
    shared = getattr(window, "shared_plan", None) or {}
    extras = plan_extras(window)
    return Plan(
        r.growth_default,
        shared.get("monthly", r.monthly_default),
        shared.get("spending", r.spending_default),
        extras["invest_freed"],
        extras["partner_monthly"],
    )


def gains_tax(snapshot: Any) -> Callable[[Decimal], Decimal] | None:
    from pyggy import reference
    from pyggy.viewmodels.whatif import gains_tax_for

    return gains_tax_for(
        snapshot.profile or {}, reference.tax_years(), snapshot.generated_at.astimezone().year
    )


def open_in_retirement(window: Any, title: str, change: Decimal, more: Decimal) -> None:
    """Carry the what-if over to Retirement. It saves nothing."""
    window.go_to("retirement")
    host = window.hosts.get("retirement")
    page = host.page if host is not None else None
    if page is not None and hasattr(page, "show_whatif"):
        page.show_whatif(title, change, more)


def record_time(window: Any, model: str, seconds: float) -> None:
    t = session.Timings(json.loads(str(window.prefs.value("assistant_timings", "{}") or "{}")))
    t.add(model, seconds)
    window.prefs.setValue("assistant_timings", json.dumps(t.seconds))


def usual_time(window: Any, model: str) -> tuple[float, float] | None:
    try:
        raw = json.loads(str(window.prefs.value("assistant_timings", "{}") or "{}"))
    except json.JSONDecodeError:
        return None
    return session.Timings(raw).usual(model)


# -- the tab ---------------------------------------------------------------------------------
class UsingPanel(Card):
    """What it's using: who, the figures behind the latest answer, the what-if running."""

    def __init__(self) -> None:
        super().__init__("What it’s using")
        self.looking = label("", muted=True, wrap=True)
        self.body.addWidget(self.looking)
        self.body.addWidget(label("Figures", "cardTitle"))
        self.figures = QVBoxLayout()
        self.body.addLayout(self.figures)
        self.figures.addWidget(
            label(
                "Nothing yet. The figures behind each answer show up here.", muted=True, wrap=True
            )
        )
        self.body.addWidget(label("What-if running", "cardTitle"))
        self.whatif = label("None", muted=True, wrap=True)
        self.body.addWidget(self.whatif)
        self.body.addWidget(label("Nothing in Pyggy changes.", muted=True))
        self.model = label("", muted=True, wrap=True)
        self.body.addWidget(self.model)

    def show_info(self, who: str, when: str, model: str) -> None:
        self.looking.setText(f"Looking at {who}, {when}")
        self.model.setText(
            f"Model: {model_name(model) if model else 'none yet'}\nRuns on: this computer\n"
            "Can: answer from your figures and run what-ifs. Can’t: change anything or trade."
        )

    def show_lookups(self, lookups: list[dict[str, Any]]) -> None:
        _clear(self.figures)
        tabs: list[str] = []
        for lk in lookups:
            tab = (lk.get("result") or {}).get("tab")
            if tab and tab not in tabs:
                tabs.append(tab)
        for t in tabs:
            self.figures.addWidget(label(f"from {t} \u203a"))
        runs = [
            (lk.get("result") or {}).get("title") for lk in lookups if lk.get("tool") == "what_if"
        ]
        self.whatif.setText(runs[-1] if runs and runs[-1] else "None")


class AssistantPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.summary = Summary()
        self.summary.setText(SUMMARY)
        top.addWidget(self.summary, 1)
        lay.addLayout(top)
        bar = QHBoxLayout()
        self.model_label = label("", muted=True)
        bar.addWidget(self.model_label)
        bar.addWidget(
            button(
                "Add or change models", lambda: window.open_sub("assistant-settings"), kind="link"
            )
        )
        bar.addStretch()
        bar.addWidget(button("Past chats", self._past))
        bar.addWidget(button("New chat", lambda: self.chat.new_chat()))
        self.using_button = button("What it’s using", self._toggle_panel)
        bar.addWidget(self.using_button)
        lay.addLayout(bar)
        row = QHBoxLayout()
        self.chat = ChatView(window)
        row.addWidget(self.chat, 1)
        self.panel = UsingPanel()
        self.panel.setFixedWidth(300)
        row.addWidget(self.panel)
        lay.addLayout(row, 1)
        self.chat.figures_changed.connect(self.panel.show_lookups)
        self._panel_forced = False

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.chat.show_snapshot(snapshot, ui.hide_amounts)
        s = self.chat.settings()
        self.model_label.setText(
            f"{model_name(s.model)} · on this computer" if s.model else "No model chosen yet"
        )
        person = self.window_ref.view_person()
        names = fmt.first_names(snapshot.profile)
        who = names[person] if person else ("Together" if snapshot.two_people else "your money")
        self.panel.show_info(
            who, fmt.when_short(snapshot.generated_at, snapshot.generated_at), s.model
        )
        self._place_panel()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._place_panel()

    def _place_panel(self) -> None:
        wide = self.width() >= PANEL_BELOW - 260  # the sidebar takes about 260
        self.using_button.setVisible(not wide)
        self.panel.setVisible(wide or self._panel_forced)

    def _toggle_panel(self) -> None:
        self._panel_forced = not self._panel_forced
        self._place_panel()

    def _past(self) -> None:
        PastChats(self.window_ref, self.chat).exec()


class PastChats(QDialog):
    """Past chats: Today, Last 7 days and Earlier; search; Delete with Undo."""

    def __init__(self, window: Any, chat: ChatView) -> None:
        super().__init__(window)
        self.setWindowTitle("Past chats")
        self.resize(480, 520)
        self.window_ref, self.chat = window, chat
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search questions and answers")
        self.search.textChanged.connect(lambda _t: self._load())
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._open)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(button("Open", lambda: self._open(self.list.currentItem())))
        row.addWidget(button("Delete", self._delete))
        self.undo = button("Undo", self._undo)
        self.undo.hide()
        row.addWidget(self.undo)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(
            label(
                "Kept on this computer until you delete them. Change this in Settings.",
                muted=True,
                wrap=True,
            )
        )
        self.deleted: str | None = None
        self._load()

    def _load(self) -> None:
        term = self.search.text()

        def work(db: Any) -> list[Any]:
            from pyggy.storage.repos import chats

            return chats.list_chats(db, term)

        self.window_ref.read(work, self._fill)

    def _fill(self, rows: list[Any]) -> None:
        self.list.clear()
        now = datetime.now(UTC)
        groups = (
            ("Today", timedelta(days=1)),
            ("Last 7 days", timedelta(days=7)),
            ("Earlier", None),
        )
        placed: set[str] = set()
        for name, within in groups:
            members = [
                c
                for c in rows
                if c.id not in placed and (within is None or now - c.updated_at <= within)
            ]
            if not members:
                continue
            head = QListWidgetItem(name)
            head.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(head)
            for c in members:
                placed.add(c.id)
                item = QListWidgetItem(f"  {c.title}")
                item.setData(Qt.ItemDataRole.UserRole, c.id)
                self.list.addItem(item)
        if not rows:
            self.list.addItem(QListWidgetItem("No chats match."))

    def _open(self, item: QListWidgetItem | None) -> None:
        cid = item.data(Qt.ItemDataRole.UserRole) if item else None
        if cid:
            self.chat.open_chat(str(cid))
            self.accept()

    def _delete(self) -> None:
        item = self.list.currentItem()
        cid = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not cid:
            return

        def work(db: Any) -> None:
            from pyggy.storage.repos import chats

            chats.delete(db, str(cid))

        self.deleted = str(cid)
        self.window_ref.read(work, lambda _r: self._load())
        self.undo.show()

    def _undo(self) -> None:
        cid = self.deleted
        if not cid:
            return

        def work(db: Any) -> None:
            from pyggy.storage.repos import chats

            chats.undo_delete(db, cid)

        self.window_ref.read(work, lambda _r: self._load())
        self.undo.hide()
