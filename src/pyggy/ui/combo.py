"""Reading an enum back out of a QComboBox.

Qt stores a StrEnum item's data as its plain text, so ``currentData()`` returns "person2",
not ``Owner.PERSON_2``: an ``isinstance`` or ``is`` check on it is always false. Read enum
menus with ``enum_data``.
"""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtWidgets import QComboBox


def enum_data[E: StrEnum](combo: QComboBox, kind: type[E]) -> E | None:
    """The selected item's data as ``kind``, or None when it isn't one ("Mixed", nothing)."""
    value = combo.currentData()
    if isinstance(value, kind):
        return value
    try:
        return kind(value) if isinstance(value, str) else None
    except ValueError:
        return None
