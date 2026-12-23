"""Small helpers shared by bare-bones pages."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
)

RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def make_table(headers: Sequence[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(list(headers))
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setDefaultAlignment(LEFT)
    table.setAlternatingRowColors(False)
    table.setShowGrid(False)  # horizontal rules only, drawn by the stylesheet
    table.verticalHeader().setDefaultSectionSize(24)
    return table


def fill_table(
    table: QTableWidget,
    rows: Sequence[Sequence[str]],
    *,
    keys: Sequence[str] | None = None,
    right_align: Sequence[int] = (),
) -> None:
    """Replace all rows. ``keys`` are stored on column 0 (UserRole) to find the row's item."""
    table.setUpdatesEnabled(False)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            item = QTableWidgetItem(text)
            if c in right_align:
                item.setTextAlignment(RIGHT)
            if c == 0 and keys is not None:
                item.setData(Qt.ItemDataRole.UserRole, keys[r])
            table.setItem(r, c, item)
    table.setUpdatesEnabled(True)


def selected_key(table: QTableWidget) -> str | None:
    row = table.currentRow()
    item = table.item(row, 0) if row >= 0 else None
    value = item.data(Qt.ItemDataRole.UserRole) if item else None
    return str(value) if value is not None else None


PILL_ROLE = int(Qt.ItemDataRole.UserRole) + 1  # "warn": draw the cell text as a warning pill


class PillDelegate(QStyledItemDelegate):
    """Draws "over by 41"-style cells as a rounded warning label (design: Needs attention)."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        if index.data(PILL_ROLE) != "warn":
            super().paint(painter, option, index)
            return
        from pyggy.ui import theme

        colors = theme.manager().colors
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        font = option.font
        font.setWeight(font.Weight.DemiBold)
        metrics = option.fontMetrics
        width = metrics.horizontalAdvance(text) + 16
        rect = option.rect
        pill = QRectF(rect.right() - width - 4, rect.center().y() - 9, width, 18)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["warnbg"]))
        painter.drawRoundedRect(pill, 6, 6)
        painter.setPen(QColor(colors["warn"]))
        painter.setFont(font)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


# (share of budget used, hidden) or (share of the biggest, hidden, False): no budget or usual
# month yet, so the bar compares categories with each other and has no marker
METER_ROLE = int(Qt.ItemDataRole.UserRole) + 3


class MeterDelegate(QStyledItemDelegate):
    """A budget meter in a table cell: fill = share used; the line marks the budget."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        data = index.data(METER_ROLE)
        if data is None:
            super().paint(painter, option, index)
            return
        from PySide6.QtGui import QBrush

        from pyggy.ui import theme

        share, hidden = data[0], data[1]
        marked = data[2] if len(data) > 2 else True
        c = theme.manager().colors
        rect = option.rect.adjusted(4, 0, -4, 0)
        bar = QRectF(rect.left(), rect.center().y() - 4, rect.width() * 0.8, 8)
        painter.save()
        painter.fillRect(bar, QColor(c["soft"]))
        if not hidden and not marked:
            fill = QRectF(bar.left(), bar.top(), bar.width() * max(0.0, min(share, 1.0)), 8)
            painter.fillRect(fill, QColor(c["inv"]))
            painter.restore()
            return
        if not hidden:
            used = min(share, 1.25) / 1.25
            fill = QRectF(bar.left(), bar.top(), bar.width() * used, bar.height())
            if share > 1:
                painter.fillRect(fill, QBrush(QColor(c["spend"]), Qt.BrushStyle.BDiagPattern))
            else:
                painter.fillRect(fill, QColor(c["inv"]))
        mark = bar.left() + bar.width() / 1.25
        painter.fillRect(QRectF(mark - 1, bar.top() - 4, 2, 16), QColor(c["ink"]))
        painter.restore()


def plan_extras(window: Any) -> dict[str, Any]:
    """The "Invest what childcare frees up" tick and "Partner invests a month": one saved
    pair, used by Retirement, When to quit, Today, Goals and the PDF, so they all agree."""
    from decimal import Decimal, InvalidOperation

    prefs = window.prefs
    try:
        partner = Decimal(str(prefs.value("partner_invests", "0") or "0"))
    except InvalidOperation:
        partner = Decimal(0)
    return {"invest_freed": window.pref_bool("invest_freed", False), "partner_monthly": partner}
