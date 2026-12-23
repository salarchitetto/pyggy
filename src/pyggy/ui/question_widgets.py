"""One widget per question type (pyggy.viewmodels.questions). Each reports ``changed``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui.design import tokens
from pyggy.ui.widgets import label
from pyggy.viewmodels.questions import Question, toggle_multi


class Answer(QWidget):
    changed = Signal()

    def value(self) -> Any:  # pragma: no cover - overridden
        return None


def _pill(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setCheckable(True)
    b.setProperty("pill", True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class ChoiceAnswer(Answer):
    """One option; clicking the chosen one again clears it (skipped)."""

    def __init__(self, q: Question, current: Any, multi: bool = False) -> None:
        super().__init__()
        self.q, self.multi = q, multi
        self.selected: list[str] = list(current or []) if multi else ([current] if current else [])
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.buttons: dict[str, QPushButton] = {}
        for opt in q.options:
            b = _pill(opt)
            b.clicked.connect(lambda _c=False, o=opt: self._click(o))
            self.buttons[opt] = b
            lay.addWidget(b)
        lay.addStretch()
        self._sync()

    def _click(self, option: str) -> None:
        if self.multi:
            self.selected = toggle_multi(self.q, self.selected, option)
        else:
            self.selected = [] if self.selected == [option] else [option]
        self._sync()
        self.changed.emit()

    def _sync(self) -> None:
        for opt, b in self.buttons.items():
            b.setChecked(opt in self.selected)

    def value(self) -> Any:
        if self.multi:
            return list(self.selected) or None
        return self.selected[0] if self.selected else None


class NumberAnswer(Answer):
    def __init__(self, q: Question, current: Any, placeholder: str = "") -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if q.pre:
            lay.addWidget(label(q.pre))
        self.edit = QLineEdit(str(current or ""))
        self.edit.setPlaceholderText(placeholder)
        self.edit.setMaximumWidth(180)
        self.edit.setAccessibleName(q.title)
        self.edit.textChanged.connect(lambda _t: self.changed.emit())
        lay.addWidget(self.edit)
        if q.post:
            lay.addWidget(label(q.post, muted=True))
        lay.addStretch()

    def value(self) -> Any:
        return self.edit.text().strip() or None


class PairAnswer(Answer):
    """Names or ages: one box, or two with "and" for a couple."""

    def __init__(self, q: Question, current: Any, two: bool, numeric: bool) -> None:
        super().__init__()
        cur = list(current or [])
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edits: list[QLineEdit] = []
        for i in range(2 if two else 1):
            if i:
                lay.addWidget(label("and", muted=True))
            e = QLineEdit(str(cur[i]) if i < len(cur) and cur[i] is not None else "")
            e.setMaximumWidth(110 if numeric else 200)
            e.setAccessibleName(f"{q.title} {i + 1}")
            e.textChanged.connect(lambda _t: self.changed.emit())
            self.edits.append(e)
            lay.addWidget(e)
        if q.post:
            lay.addWidget(label(q.post, muted=True))
        lay.addStretch()

    def value(self) -> Any:
        vals = [e.text().strip() for e in self.edits]
        return vals if any(vals) else None


class KidAgesAnswer(Answer):
    """Ages only, never names: a row per child with − and +, and Add a child."""

    def __init__(self, q: Question, current: Any) -> None:
        super().__init__()
        self.ages: list[int] = [int(a) for a in (current or [])]
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self._render()

    def _render(self) -> None:
        while self.lay.count():
            item = self.lay.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        for i, age in enumerate(self.ages):
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(label(f"Child {i + 1}"))
            for text, step, name in (("−", -1, "younger"), ("+", 1, "older")):
                if step > 0:
                    rl.addWidget(label(str(age) if age else "under 1"))
                b = QPushButton(text)
                b.setFixedWidth(32)
                b.setAccessibleName(f"Child {i + 1}, {name}")
                b.clicked.connect(lambda _c=False, j=i, s=step: self._bump(j, s))
                rl.addWidget(b)
            rm = QPushButton("×")
            rm.setFixedWidth(32)
            rm.setAccessibleName(f"Remove child {i + 1}")
            rm.clicked.connect(lambda _c=False, j=i: self._remove(j))
            rl.addWidget(rm)
            rl.addStretch()
            self.lay.addWidget(row)
        add = QPushButton("+ Add a child")
        add.clicked.connect(self._add)
        self.lay.addWidget(add, 0, Qt.AlignmentFlag.AlignLeft)

    def _bump(self, i: int, step: int) -> None:
        self.ages[i] = max(0, min(25, self.ages[i] + step))
        self._render()
        self.changed.emit()

    def _remove(self, i: int) -> None:
        del self.ages[i]
        self._render()
        self.changed.emit()

    def _add(self) -> None:
        self.ages.append(5)
        self._render()
        self.changed.emit()

    def value(self) -> Any:
        return list(self.ages) or None


class StateAnswer(Answer):
    def __init__(self, q: Question, current: Any) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        self.combo.addItem("Choose a state", None)
        for s in q.options:
            self.combo.addItem(s, s)
        self.combo.setCurrentIndex(max(0, self.combo.findData(current)))
        self.combo.currentIndexChanged.connect(lambda _i: self.changed.emit())
        lay.addWidget(self.combo)
        lay.addStretch()

    def value(self) -> Any:
        return self.combo.currentData()


class Pair529Answer(Answer):
    def __init__(self, q: Question, current: Any) -> None:
        super().__init__()
        cur = dict(current or {})
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.balance, self.monthly = (
            QLineEdit(str(cur.get("balance") or "")),
            QLineEdit(str(cur.get("monthly") or "")),
        )
        for pre, edit, post in (
            ("$", self.balance, "in it now, and $"),
            (None, self.monthly, "added a month"),
        ):
            if pre:
                lay.addWidget(label(pre))
            edit.setMaximumWidth(120)
            edit.textChanged.connect(lambda _t: self.changed.emit())
            lay.addWidget(edit)
            lay.addWidget(label(post, muted=True))
        lay.addStretch()

    def value(self) -> Any:
        b, m = self.balance.text().strip(), self.monthly.text().strip()
        return {"balance": b, "monthly": m} if b or m else None


TWO_NUMBERS: dict[str, tuple[tuple[str, str, str], tuple[str, str, str]]] = {
    # question: ((key, before, after), (key, before, after))
    "partner_pay": (
        ("take_home", "$", "a month take-home, and $"),
        ("gross", "", "a year before tax"),
    ),
    # A share of pay is what most people know (and what their plan is set to).
    "k401": (
        ("pct_of_pay", "", "% of each paycheck, with a match of"),
        ("match_pct", "", "% of pay"),
    ),
    "partner_k401": (
        ("pct_of_pay", "", "% of each paycheck, with a match of"),
        ("match_pct", "", "% of pay"),
    ),
}


class TwoNumbersAnswer(Answer):
    """Two amounts in one sentence, e.g. take-home and pay before tax."""

    def __init__(self, q: Question, current: Any) -> None:
        super().__init__()
        cur = dict(current or {})
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.keys: list[str] = []
        self.edits: list[QLineEdit] = []
        for key, pre, post in TWO_NUMBERS[q.id]:
            if pre:
                lay.addWidget(label(pre))
            edit = QLineEdit(str(cur.get(key) or ""))
            edit.setMaximumWidth(120)
            edit.setAccessibleName(f"{q.title}: {post}")
            edit.textChanged.connect(lambda _t: self.changed.emit())
            lay.addWidget(edit)
            lay.addWidget(label(post, muted=True))
            self.keys.append(key)
            self.edits.append(edit)
        lay.addStretch()

    def value(self) -> Any:
        vals = {k: e.text().strip() for k, e in zip(self.keys, self.edits, strict=True)}
        return vals if any(vals.values()) else None


class ListAnswer(Answer):
    """A list you add to: press Enter, pick a suggestion (towns), or paste a comma-separated
    list (towns). Duplicates are ignored. Towns are stored with their state."""

    def __init__(
        self,
        q: Question,
        current: Any,
        *,
        towns: bool,
        suggestions: Sequence[tuple[str, str]] = (),
        default_state: Callable[[], str] = lambda: "",
        ask_state: Callable[[str, list[str]], str | None] | None = None,
    ) -> None:
        super().__init__()
        self.towns = towns
        self.items: list[Any] = list(current or [])
        self.suggestions = list(suggestions)
        self.default_state, self.ask_state = default_state, ask_state
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        self.lay.addLayout(self.chips)
        row = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Town, state" if towns else "Street address, town, state")
        self.edit.returnPressed.connect(self._add_typed)
        if towns and self.suggestions:
            model = QStringListModel([f"{n}, {s}" for n, s in self.suggestions])
            completer = QCompleter(model, self)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
            completer.activated.connect(self._picked)
            self.edit.setCompleter(completer)
        row.addWidget(self.edit, 1)
        add = QPushButton("Add")
        add.clicked.connect(self._add_typed)
        row.addWidget(add)
        self.lay.addLayout(row)
        self._render()

    def _key(self, item: Any) -> str:
        if isinstance(item, dict):
            return f"{item.get('name', '').lower()}|{item.get('state', '').upper()}"
        return str(item).strip().lower()

    def _picked(self, text: str) -> None:
        self._add_text(text)
        self.edit.clear()

    def _add_typed(self) -> None:
        text = self.edit.text()
        if self.towns and "," in text:
            self.add_many(text)  # one "Town, ST", or a pasted list
        else:
            self._add_text(text)
        self.edit.clear()

    def _add_text(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        item: Any = text
        if self.towns:
            name, _sep, state = text.partition(",")
            name, state = name.strip(), state.strip().upper()
            if not state:
                matches = sorted({s for n, s in self.suggestions if n.lower() == name.lower()})
                if len(matches) == 1:
                    state = matches[0]
                elif len(matches) > 1 and self.ask_state is not None:
                    state = self.ask_state(name, matches) or ""
                    if not state:
                        return
                else:
                    state = self.default_state()
            item = {"name": name, "state": state}
        if self._key(item) in {self._key(i) for i in self.items}:
            return  # duplicates are ignored
        self.items.append(item)
        self._render()
        self.changed.emit()

    def add_many(self, text: str) -> None:
        """A pasted comma-separated list of towns ("Town, ST" pairs are kept together)."""
        tokens_ = [t.strip() for t in text.split(",") if t.strip()]
        i = 0
        while i < len(tokens_):
            if i + 1 < len(tokens_) and len(tokens_[i + 1]) == 2 and tokens_[i + 1].isalpha():
                self._add_text(f"{tokens_[i]}, {tokens_[i + 1]}")
                i += 2
            else:
                self._add_text(tokens_[i])
                i += 1

    def _render(self) -> None:
        while self.chips.count():
            item = self.chips.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        for i, it in enumerate(self.items):
            text = f"{it['name']}, {it['state']}" if isinstance(it, dict) else str(it)
            chip = QPushButton(f"{text}  ×")
            chip.setProperty("pill", True)
            chip.setAccessibleName(f"Remove {text}")
            chip.clicked.connect(lambda _c=False, j=i: self._remove(j))
            self.chips.addWidget(chip)
        self.chips.addStretch()

    def _remove(self, i: int) -> None:
        del self.items[i]
        self._render()
        self.changed.emit()

    def value(self) -> Any:
        return list(self.items)


class ThemeAnswer(Answer):
    def __init__(self, q: Question, current: Any) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        for name in tokens.theme_names():
            self.combo.addItem(name, name)
        self.combo.setCurrentIndex(max(0, self.combo.findData(current or tokens.default_theme())))
        self.combo.currentIndexChanged.connect(lambda _i: self.changed.emit())
        lay.addWidget(self.combo)
        lay.addStretch()

    def value(self) -> Any:
        return self.combo.currentData()


def make_answer(q: Question, current: Any, answers: dict[str, Any], **kw: Any) -> Answer:
    two = answers.get("who") == "Me and a partner"
    if q.kind == "choice":
        from dataclasses import replace

        from pyggy.viewmodels.questions import options_for

        return ChoiceAnswer(replace(q, options=options_for(q, answers)), current)
    if q.kind == "multi":
        return ChoiceAnswer(q, current, multi=True)
    if q.kind == "names":
        return PairAnswer(q, current, two, numeric=False)
    if q.kind == "ages":
        return PairAnswer(q, current, two, numeric=True)
    if q.kind == "kid_ages":
        return KidAgesAnswer(q, current)
    if q.kind == "state":
        return StateAnswer(q, current)
    if q.kind == "list_towns":
        return ListAnswer(q, current, towns=True, **kw)
    if q.kind == "list_addresses":
        return ListAnswer(q, current, towns=False)
    if q.kind == "theme":
        return ThemeAnswer(q, current)
    if q.id == "balance_529":
        return Pair529Answer(q, current)
    if q.id in TWO_NUMBERS:
        return TwoNumbersAnswer(q, current)
    return NumberAnswer(q, current, kw.get("placeholder", ""))
