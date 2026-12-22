"""Net worth, all years (canvas "NetWorth", "NetWorthImport"). Opened from Finances.

Summary: Your net worth is up {amount} since {start}. You saved {amount} of that, and the
market added {amount}. Three sources, always labeled: saved by Pyggy (exact), worked back
from transactions (est.), imported. Added accounts are marked, not counted as gains.
"""

from __future__ import annotations

import itertools
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
)

from finance_core.history import ESTIMATED, IMPORTED, SAVED
from pyggy.importers import networth_sheet as sheet
from pyggy.services import history as history_service
from pyggy.storage.db import Database
from pyggy.ui.charts import Series, TimeChart
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

ZERO = Decimal(0)


class NetWorthPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_nw = Tile("hero", "Net worth", lead=True)
        self.t_saved = Tile("butter", "Money you saved")
        self.t_market = Tile("sky", "Market")
        self.t_avg = Tile("mist", "Average month")
        for t, stretch in (
            (self.t_nw, 13),
            (self.t_saved, 10),
            (self.t_market, 10),
            (self.t_avg, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        self.chart_card = Card("Net worth over time")
        self.chart_card.add_header_widget(
            label("Solid: saved by Pyggy · dotted: est. · dashed: imported", muted=True)
        )
        self.chart = TimeChart(260)
        self.chart_card.body.addWidget(self.chart)
        self.marks = label("", muted=True, wrap=True)
        self.chart_card.body.addWidget(self.marks)
        lay.addWidget(self.chart_card)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.why = Card("Why it moved")
        self.why_table = make_table(
            ["Year", "Start", "Invested", "Cash and debt", "Market", "Share of the climb"]
        )
        self.why.body.addWidget(self.why_table)
        self.why.body.addWidget(
            label(
                "Cash and debt is what you added to savings plus what you paid off. Market is "
                "whatever is left, so it includes dividends.",
                muted=True,
                wrap=True,
            )
        )
        self.sources = Card("Where this history comes from")
        self.sources.add_header_widget(button("Import a spreadsheet", self._import))
        self.src_table = make_table(["", "", ""])
        self.sources.body.addWidget(self.src_table)
        self.src_actions = QVBoxLayout()
        self.sources.body.addLayout(self.src_actions)
        row.addWidget(self.why, 3)
        row.addWidget(self.sources, 2)
        lay.addLayout(row)
        lay.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot = snapshot
        money = snapshot.money
        if money is None:
            return
        hide = ui.hide_amounts
        h = money.history
        points = h.points
        change = money.change()
        when = fmt.when_short(
            snapshot.net_worth.provenance.as_of, snapshot.generated_at, comma=True
        )
        if change is None or not points:
            self.summary.setText(
                "Net worth over time appears here once Pyggy has saved a few days of balances, "
                "or you import a spreadsheet."
            )
        else:
            start = change.start.day
            self.summary.setText(
                f"Your net worth is {'up' if change.total >= 0 else 'down'} "
                f"{fmt.money(abs(change.total), hidden=hide)} since {start:%b} {start.day}, "
                f"{start.year}. You saved {fmt.money(change.saved, hidden=hide)} of that, and "
                f"the market {'added' if change.market >= 0 else 'took away'} "
                f"{fmt.money(abs(change.market), hidden=hide)}."
            )
        self.t_nw.set(
            fmt.money(snapshot.net_worth.total, hidden=hide),
            f"up {fmt.money(change.total, hidden=hide)} since {change.start.day:%b %Y}"
            if change and change.total >= 0
            else "",
            when,
            hidden=hide,
        )
        climb = change.total if change and change.total else None
        self.t_saved.set(
            fmt.money(change.saved, hidden=hide) if change else "–",
            f"{change.saved / climb:.0%} of the climb, with your match" if change and climb else "",
            when,
            hidden=hide,
        )
        self.t_market.set(
            fmt.signed_money(change.market, hidden=hide) if change else "–",
            f"{change.market / climb:.0%} of the climb" if change and climb else "",
            when,
            hidden=hide,
        )
        monthly = _month_changes(points)
        down = sum(1 for d in monthly if d < 0)
        avg = sum(monthly, ZERO) / len(monthly) if monthly else None
        self.t_avg.set(
            fmt.signed_money(avg, hidden=hide) if avg is not None else "–",
            f"{down} of {len(monthly)} months went down" if monthly else "",
            when,
            hidden=hide,
        )
        self._chart(points, h.added, hide)
        self._why(money, hide)
        self._sources(snapshot, points, hide)

    def _chart(self, points: Any, added: Any, hide: bool) -> None:
        # One slot per month, so the chart's spacing is true to time; a month with no
        # record stays empty (a gap), never filled in.
        if points:
            first, last = points[0].day, points[-1].day
            months = (last.year - first.year) * 12 + last.month - first.month + 1
            slots: list[Any] = [None] * months
            for p in points:
                slots[(p.day.year - first.year) * 12 + p.day.month - first.month] = p
            points = slots
        self._chart_slots(points, added, hide)

    def _chart_slots(self, points: Any, added: Any, hide: bool) -> None:
        n = len(points)
        if sum(1 for p in points if p is not None) < 2:
            self.chart.set_data(0, [], hidden=hide)
            return

        def line(source: str) -> list[float | None]:
            vals: list[float | None] = []
            for i, p in enumerate(points):
                if p is None:
                    vals.append(None)
                    continue
                nxt = points[i + 1] if i + 1 < n else None
                near = p.source == source or (nxt is not None and nxt.source == source)
                vals.append(float(p.total) if near else None)  # joined to the next piece
            return vals

        def joined(vals: list[float | None]) -> list[float | None]:
            """Imported rows are often monthly or yearly: the dashed line joins them across
            empty months (drawing only; nothing is stored or shown as a figure there)."""
            known = [i for i, v in enumerate(vals) if v is not None]
            out = list(vals)
            for a, b in itertools.pairwise(known):
                va, vb = vals[a], vals[b]
                if va is None or vb is None:
                    continue
                for i in range(a + 1, b):
                    out[i] = va + (vb - va) * (i - a) / (b - a)
            return out

        def band(get: Any) -> list[float | None]:
            return [float(get(p)) if p is not None and p.has_bands else None for p in points]

        series = [
            Series(line(SAVED), "inv", "solid", 2.4, "Net worth"),
            Series(line(ESTIMATED), "inv", "dotted", 2.0, "Net worth, est."),
            Series(joined(line(IMPORTED)), "inv", "dashed", 2.0, "Net worth, imported"),
            Series(band(lambda p: p.investments), "k401", "solid", 1.4, "Investments"),
            Series(band(lambda p: p.cash), "muted", "solid", 1.2, "Cash"),
            Series(band(lambda p: p.debts), "spend", "solid", 1.2, "Debts (owed)"),
        ]
        step = max(1, n // 6)
        labels = {i: f"{p.day:%b %Y}" for i, p in enumerate(points) if p and i % step == 0}
        added_days = {m.day: m for m in added}
        tips: list[tuple[str, list[tuple[str, str]]]] = []
        for p in points:
            if p is None:
                tips.append(("No record this month", [("Net worth", "gap: not filled in")]))
                continue
            rows = [("Net worth", fmt.money(p.total, hidden=hide))]
            if p.has_bands:
                rows += [
                    ("Investments", fmt.money(p.investments, hidden=hide)),
                    ("Cash", fmt.money(p.cash, hidden=hide)),
                    ("Debts", fmt.money(p.debts, hidden=hide)),
                ]
            rows.append(
                (
                    "Source",
                    {"saved": "saved by Pyggy", "est": "est., worked back", "imported": "imported"}[
                        p.source
                    ],
                )
            )
            if p.day in added_days:
                rows.append(("Added", f"{added_days[p.day].name}: not a gain"))
            tips.append((f"{p.day:%b} {p.day.day}, {p.day.year}", rows))
        self.chart.set_data(n, series, x_labels=labels, tips=tips, hidden=hide)
        if added:
            names = ", ".join(f"{m.name} ({m.day:%b %Y})" for m in added[:4])
            self.marks.setText(
                f"Accounts added that already existed: {names}. Their first balance isn’t "
                "counted as saved or as market."
            )
        else:
            self.marks.setText("")

    def _why(self, money: Any, hide: bool) -> None:
        own = [p for p in money.history.points if p.has_bands]
        years = sorted({p.day.year for p in own})
        rows = []
        for y in years:
            start = next((p for p in own if p.day.year == y), None)
            if start is None:
                continue
            c = money.change(start.day)
            end_year = [p for p in own if p.day.year == y]
            if c is None or len(end_year) < 2:
                continue
            from finance_core.history import History
            from finance_core.profile import net_worth_change

            sub = History(tuple(end_year), money.history.added, money.history.no_data_before)
            yc = net_worth_change(sub, money.months)
            if yc is None:
                continue
            invested = sum((m.into_investments for m in money.months if m.month.year == y), ZERO)
            cash_debt = yc.saved - invested
            rows.append((y, start.total, invested, cash_debt, yc.market, yc.total))
        total_climb = sum((r[5] for r in rows), ZERO)
        self.why_table.setRowCount(len(rows))
        for i, (y, start, inv, cd, mk, climb) in enumerate(rows):
            cells = [
                str(y),
                fmt.thousands(start, hidden=hide),
                fmt.signed_thousands(inv, hidden=hide, cents=False),
                fmt.signed_thousands(cd, hidden=hide, cents=False),
                fmt.signed_thousands(mk, hidden=hide, cents=False),
                f"{climb / total_climb:.0%}" if total_climb else "–",
            ]
            for c, text in enumerate(cells):
                self.why_table.setItem(i, c, _item(text, c > 0))
        _fit(self.why_table, len(rows))

    def _sources(self, snapshot: AppSnapshot, points: Any, hide: bool) -> None:
        saved = [p.day for p in points if p.source == SAVED]
        est = [p.day for p in points if p.source == ESTIMATED]
        rows = []
        if saved:
            span = (saved[-1] - saved[0]).days + 1
            rows.append(
                (
                    "Saved every day by Pyggy",
                    f"Since {saved[0]:%b} {saved[0].day}, {saved[0].year}. {len(saved)} of "
                    f"{span} days, gaps left blank",
                    "exact",
                )
            )
        if est:
            rows.append(
                (
                    "Worked back from transactions",
                    f"{est[0]:%b %Y} to {est[-1]:%b %Y}, as far as your banks go",
                    "est.",
                )
            )
        for imp in snapshot.imports:
            rows.append(
                (
                    "Imported",
                    f"{imp.filename}: {imp.rows} rows on {imp.imported_at:%b} "
                    f"{imp.imported_at.day}" + (f", {imp.skipped} skipped" if imp.skipped else ""),
                    "imported",
                )
            )
        self.src_table.setRowCount(len(rows))
        for i, cells in enumerate(rows):
            for c, text in enumerate(cells):
                self.src_table.setItem(i, c, _item(text, False, c == 2))
        _fit(self.src_table, len(rows), stretch=1)
        while self.src_actions.count():
            old = self.src_actions.takeAt(0)
            w = old.widget() if old is not None else None
            if w is not None:
                w.deleteLater()
        for imp in snapshot.imports:
            self.src_actions.addWidget(
                button(f"Remove the import of {imp.filename}", self._remover(imp.id))
            )

    def _remover(self, import_id: int) -> Any:
        return lambda: self.window_ref.write(
            lambda db: history_service.remove_import(db, import_id), "Import removed."
        )

    # -- import -------------------------------------------------------------------
    def _import(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, "Import past net worth", str(Path.home()), "Spreadsheets (*.xlsx *.xlsm *.csv)"
        )
        if not name:
            return
        path = Path(name)
        try:
            headers, rows = sheet.read_table(path)
        except Exception as exc:  # any unreadable file: say so, change nothing
            QMessageBox.warning(self, "Import past net worth", f"Couldn’t read that file: {exc}")
            return
        dlg = ImportDialog(self, path.name, headers, rows, self._saved_days())
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        mapped, skipped = sheet.map_rows(rows, dlg.columns())

        def work(db: Database) -> Any:
            return history_service.import_net_worth(db, path.name, mapped, skipped)

        def done(info: Any) -> None:
            self.window_ref.notify(
                f"Imported {info.rows} rows from {info.filename}"
                + (f"; {info.skipped} left out." if info.skipped else ".")
            )
            self.window_ref.refresh(sync=False)

        self.window_ref.read(work, done)

    def _saved_days(self) -> set[date]:
        money = self.snapshot.money if self.snapshot else None
        return {p.day for p in money.history.points if p.source == SAVED} if money else set()


class ImportDialog(QDialog):
    """Match columns, show a preview, count what will be added and skipped."""

    def __init__(
        self,
        parent: Any,
        filename: str,
        headers: list[str],
        rows: list[list[object]],
        saved: set[date],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import past net worth")
        self.resize(760, 520)
        self.headers, self.rows, self.saved = headers, rows, saved
        lay = QVBoxLayout(self)
        lay.addWidget(
            QLabel(
                f"{filename} has {len(rows)} rows. Check that each column landed in the right "
                "place."
            )
        )
        form = QFormLayout()
        guessed = sheet.guess_columns(headers)
        self.combos: dict[str, QComboBox] = {}
        for role in sheet.BAND_ROLES:
            combo = QComboBox()
            combo.addItem("(none)", None)
            for i, h in enumerate(headers):
                combo.addItem(h or f"Column {i + 1}", i)
            g = guessed.get(role)
            combo.setCurrentIndex(0 if g is None else g + 1)
            combo.currentIndexChanged.connect(self._preview)
            self.combos[role] = combo
            form.addRow(role.capitalize(), combo)
        lay.addLayout(form)
        self.table = make_table(["Date", "Cash", "Investments", "Debts", "Net worth"])
        lay.addWidget(self.table, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        lay.addWidget(self.message)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._preview()

    def columns(self) -> dict[str, int | None]:
        return {role: combo.currentData() for role, combo in self.combos.items()}

    def _preview(self) -> None:
        mapped, skipped = sheet.map_rows(self.rows, self.columns())
        clash = sum(1 for r in mapped if r.day in self.saved)
        adding = len(mapped) - clash
        self.table.setRowCount(min(len(mapped), 14))
        for i, r in enumerate(mapped[:14]):
            for c, v in enumerate([r.cash, r.investments, r.debts, r.total]):
                self.table.setItem(i, c + 1, _item(f"{v:,.0f}" if v is not None else "–"))
            self.table.setItem(i, 0, _item(f"{r.day:%b} {r.day.day}, {r.day.year}", False))
        parts = []
        if skipped:
            parts.append(
                f"{skipped} row{'s' if skipped != 1 else ''} without a date or figures "
                "will be left out."
            )
        if clash:
            parts.append(
                f"{clash} day{'s' if clash != 1 else ''} Pyggy already saved will be skipped."
            )
        parts.append("Nothing Pyggy already saved will change. You can remove the import later.")
        self.message.setText(" ".join(parts))
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(f"Import {adding} row{'s' if adding != 1 else ''}")
        ok.setEnabled(adding > 0)


def _month_changes(points: Any) -> list[Decimal]:
    """Change in each month that has a point at its end and at the end of the month before."""
    by_month: dict[tuple[int, int], Decimal] = {}
    for p in points:
        by_month[(p.day.year, p.day.month)] = p.total
    keys = sorted(by_month)
    out = []
    for a, b in itertools.pairwise(keys):
        consecutive = (b[0] * 12 + b[1]) - (a[0] * 12 + a[1]) == 1
        if consecutive:
            out.append(by_month[b] - by_month[a])
    return out
