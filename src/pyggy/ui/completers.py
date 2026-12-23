"""Suggestions while typing a town or a state, from lists bundled with Pyggy: instant, offline,
and nothing typed leaves the computer."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import QCompleter, QLineEdit, QWidget

from finance_core.reference import STATE_ABBR


def town_completer(parent: QWidget, extra: Iterable[tuple[str, str]] = ()) -> QCompleter:
    """ "Montclair, NJ" style suggestions for every US town (plus ``extra`` names)."""
    from pyggy import reference

    towns = sorted({*reference.us_places(), *extra})
    completer = QCompleter(parent)
    # The model belongs to the completer, so Python doesn't drop it.
    completer.setModel(QStringListModel([f"{n}, {s}" for n, s in towns], completer))
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
    completer.setMaxVisibleItems(10)
    return completer


def state_code(text: str) -> str:
    """'NJ', 'nj', 'New Jersey' or 'New Jersey (NJ)' -> 'NJ'. Anything else, upper-cased."""
    t = text.strip()
    if t.endswith(")") and "(" in t:
        return t[t.rindex("(") + 1 : -1].strip().upper()
    by_name = {k.casefold(): v for k, v in STATE_ABBR.items()}
    return by_name.get(t.casefold(), t.upper())


def add_state_completer(edit: QLineEdit) -> None:
    """Type 'NJ' or 'New Jer…' and pick; the box keeps the two-letter code."""
    items = [f"{name} ({code})" for name, code in sorted(STATE_ABBR.items())]
    completer = QCompleter(edit)
    completer.setModel(QStringListModel(items, completer))
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    completer.setMaxVisibleItems(10)
    edit.setCompleter(completer)
    completer.activated.connect(lambda picked: edit.setText(state_code(picked)))
    edit.editingFinished.connect(lambda: edit.setText(state_code(edit.text())))
