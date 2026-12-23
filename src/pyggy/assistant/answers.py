"""Turning the model's words into an answer Pyggy can stand behind (canvas "The conversation").

- Every number in a sentence must be one Pyggy supplied (from a lookup or what-if), or one the
  person typed in the question. A sentence with any other number is left out. Numbers may be
  rounded as written ("$355,600", "$356k" for 355,646.12), never invented.
- The model's view (after "My view:") is kept apart, unchecked: it's labelled as the model's,
  and a limit it suggests, such as 5%, may appear only there.
- Each kept sentence links to the tabs whose figures it used ("from Retirement >").
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pyggy.assistant.guard import VIEW_MARK

NUMBER = re.compile(
    r"(?<![\w.])(?P<neg>[-−])?\$?(?P<num>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?"
    r"\s?(?P<suffix>%|k\b|K\b|m\b|M\b|million\b|thousand\b|billion\b)?"
)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"$(])")
YEARS = range(1900, 2101)
SCALE = {
    "k": Decimal(1000),
    "K": Decimal(1000),
    "thousand": Decimal(1000),
    "m": Decimal(1_000_000),
    "M": Decimal(1_000_000),
    "million": Decimal(1_000_000),
    "billion": Decimal(1_000_000_000),
}


@dataclass(frozen=True)
class Figure:
    value: Decimal
    percent: bool
    tab: str


@dataclass(frozen=True)
class Sentence:
    text: str
    tabs: tuple[str, ...]  # "from {tab}" links


@dataclass(frozen=True)
class Shaped:
    sentences: tuple[Sentence, ...]
    view: str  # the model's own view, "" when it gave none
    dropped: tuple[str, ...] = field(default_factory=tuple)  # sentences left out

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.sentences)


@dataclass(frozen=True)
class _Num:
    value: Decimal
    percent: bool
    tolerance: Decimal
    year_like: bool


def _numbers(text: str) -> list[_Num]:
    out = []
    for m in NUMBER.finditer(text):
        digits = m.group("num").replace(",", "")
        dec = m.group("dec") or ""
        suffix = m.group("suffix") or ""
        try:
            value = Decimal(digits + dec)
        except InvalidOperation:
            continue
        scale = SCALE.get(suffix, Decimal(1))
        if dec:
            tolerance = Decimal(5) * Decimal(10) ** -(len(dec))  # half the last digit, written
        else:
            zeros = len(digits) - len(digits.rstrip("0")) if digits != "0" else 0
            tolerance = Decimal(5) * Decimal(10) ** (zeros - 1) if zeros else Decimal("0.5")
        if m.group("neg"):
            value = -value
        out.append(
            _Num(
                value * scale,
                suffix == "%",
                tolerance * scale,
                not dec and not suffix and int(digits) in YEARS and "," not in m.group("num"),
            )
        )
    return out


def figures_from(lookups: Sequence[Mapping[str, Any]]) -> list[Figure]:
    """Every number Pyggy handed the model, with the tab it came from. Dates give their year,
    month and day; now/after rows also give the change between them."""
    out: list[Figure] = []

    def walk(value: Any, tab: str, key: str = "") -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, int | float | Decimal):
            d = Decimal(str(value))
            percent = key.endswith("pct") or key.endswith("_percent")
            out.append(Figure(d, percent, tab))
            if not percent and abs(d) < 1 and "share" in key:
                out.append(Figure(d * 100, True, tab))
            return
        if isinstance(value, str):
            if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", value):
                parts = [int(x) for x in value.split("-")]
                out.extend(Figure(Decimal(x), False, tab) for x in parts)
            return
        if isinstance(value, Mapping):
            now, after = value.get("now"), value.get("after")
            if isinstance(now, int | float | Decimal) and isinstance(after, int | float | Decimal):
                change = Decimal(str(after)) - Decimal(str(now))
                out.extend((Figure(change, False, tab), Figure(abs(change), False, tab)))
            for k, v in value.items():
                walk(v, tab, str(k))
            return
        if isinstance(value, list | tuple):
            for v in value:
                walk(v, tab, key)

    for lk in lookups:
        result = lk.get("result") or {}
        walk(result, str(result.get("tab") or ""))
    return out


def _matches(n: _Num, figures: Iterable[Figure]) -> list[Figure]:
    hits = []
    for f in figures:
        if n.percent and not f.percent:
            continue
        if abs(abs(n.value) - abs(f.value)) <= n.tolerance:
            hits.append(f)
    return hits


def shape(
    text: str,
    lookups: Sequence[Mapping[str, Any]],
    question: str = "",
    today: date | None = None,
) -> Shaped:
    """Check the model's words against Pyggy's figures; see the module docstring."""
    words, _, view = text.partition(VIEW_MARK)
    figures = figures_from(lookups)
    asked = [Figure(n.value, n.percent, "") for n in _numbers(question)]
    if today is not None:
        asked += [Figure(Decimal(today.year), False, "")]
    kept: list[Sentence] = []
    dropped: list[str] = []
    for raw in SENTENCE.split(words.strip()):
        sentence = raw.strip()
        if not sentence:
            continue
        tabs: list[str] = []
        ok = True
        for n in _numbers(sentence):
            hits = _matches(n, figures) or _matches(n, asked)
            if (n.year_like and not hits) or not hits:
                ok = False
            for h in hits:
                if h.tab and h.tab not in tabs:
                    tabs.append(h.tab)
            if not ok:
                break
        if ok:
            kept.append(Sentence(sentence, tuple(tabs)))
        else:
            dropped.append(sentence)
    return Shaped(tuple(kept), view.strip(), tuple(dropped))
