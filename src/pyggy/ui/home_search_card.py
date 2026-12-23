"""Buy a home's "What you're looking for": the filters sent with a RentCast search (first row)
and the ones applied, free, to the homes already saved (second row)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLineEdit, QWidget

from finance_core.home_search import HOME_TYPES, HomeSearch
from pyggy.ui.widgets import Card, label
from pyggy.viewmodels import format as fmt

BEDS = (("Any", None), ("1+", "1"), ("2+", "2"), ("3+", "3"), ("4+", "4"), ("5+", "5"))
BATHS = (("Any", None), ("1+", "1"), ("1.5+", "1.5"), ("2+", "2"), ("2.5+", "2.5"), ("3+", "3"))
LOTS = (
    ("Any", None),
    ("0.1 acre+", "0.1"),
    ("0.25 acre+", "0.25"),
    ("0.5 acre+", "0.5"),
    ("1 acre+", "1"),
    ("2 acres+", "2"),
)
LISTED = (("Any time", None), ("Last 7 days", 7), ("Last 30 days", 30), ("Last 90 days", 90))


def _combo(options: tuple[tuple[str, object], ...]) -> QComboBox:
    box = QComboBox()
    for text, value in options:
        box.addItem(text, value)
    return box


def _pick(box: QComboBox, value: object) -> None:
    for i in range(box.count()):
        data = box.itemData(i)
        if (data is None and value is None) or (
            data is not None and value is not None and str(data) == str(value)
        ):
            box.setCurrentIndex(i)
            return


def _money(text: str) -> Decimal | None:
    t = text.strip().replace("$", "").replace(",", "").lower()
    if not t:
        return None
    scale = Decimal(1)
    if t.endswith("k"):
        t, scale = t[:-1], Decimal(1000)
    elif t.endswith("m"):
        t, scale = t[:-1], Decimal(1_000_000)
    try:
        v = Decimal(t) * scale
    except InvalidOperation:
        return None
    return v if v > 0 else None


def _whole(text: str) -> int | None:
    t = text.strip().replace(",", "")
    return int(t) if t.isdigit() and int(t) > 0 else None


class SearchCard(Card):
    """Emits ``changed`` with the new filters a moment after the last edit."""

    changed = Signal(object)

    def __init__(self) -> None:
        super().__init__("What you’re looking for")
        self._loading = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(600)
        self._timer.timeout.connect(lambda: self.changed.emit(self.value()))

        types = QHBoxLayout()
        types.setSpacing(12)
        self.types: dict[str, QCheckBox] = {}
        for t in HOME_TYPES:
            check = QCheckBox(t)
            check.toggled.connect(self._edited)
            self.types[t] = check
            types.addWidget(check)
        types.addStretch(1)

        self.price_min = QLineEdit()
        self.price_min.setPlaceholderText("No minimum")
        self.price_max = QLineEdit()
        self.price_max.setPlaceholderText("Your limit")
        self.beds = _combo(BEDS)
        self.baths = _combo(BATHS)
        self.sqft = QLineEdit()
        self.sqft.setPlaceholderText("Any size")
        self.lot = _combo(LOTS)
        self.year = QLineEdit()
        self.year.setPlaceholderText("Any year")
        self.listed = _combo(LISTED)
        for edit in (self.price_min, self.price_max, self.sqft, self.year):
            edit.textEdited.connect(self._edited)
            edit.setMaximumWidth(150)
        for box in (self.beds, self.baths, self.lot, self.listed):
            box.currentIndexChanged.connect(self._edited)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        sent = label("Sent with a search", "label")
        grid.addWidget(sent, 0, 0, 1, 8)
        grid.addLayout(types, 1, 0, 1, 8)
        for col, (text, widget) in enumerate(
            (
                ("Price from", self.price_min),
                ("to", self.price_max),
                ("Bedrooms", self.beds),
            )
        ):
            grid.addWidget(label(text, muted=True), 2, col * 2)
            grid.addWidget(widget, 2, col * 2 + 1)
        grid.addWidget(label("Filters the homes already saved, free", "label"), 3, 0, 1, 8)
        for col, (text, widget) in enumerate(
            (
                ("Bathrooms", self.baths),
                ("Size, sq ft", self.sqft),
                ("Lot", self.lot),
                ("Built in or after", self.year),
            )
        ):
            grid.addWidget(label(text, muted=True), 4, col * 2)
            grid.addWidget(widget, 4, col * 2 + 1)
        grid.addWidget(label("Listed", muted=True), 5, 0)
        grid.addWidget(self.listed, 5, 1)
        grid.setColumnStretch(8, 1)
        holder = QWidget()
        holder.setLayout(grid)
        self.body.addWidget(holder)
        self.note = label("", muted=True, wrap=True)
        self.body.addWidget(self.note)

    def _edited(self, *_args: object) -> None:
        if not self._loading:
            self._timer.start()

    def set_value(self, search: HomeSearch, affordable_note: str) -> None:
        """Show saved filters without counting it as an edit."""
        if self._timer.isActive():
            return  # the person is mid-edit; don't overwrite what they're typing
        self._loading = True
        try:
            for t, box in self.types.items():
                box.setChecked(t in search.types)
            self.price_min.setText(fmt.money(search.price_min) if search.price_min else "")
            self.price_max.setText(fmt.money(search.price_max) if search.price_max else "")
            _pick(self.beds, search.beds_min)
            _pick(self.baths, search.baths_min)
            self.sqft.setText(f"{search.sqft_min:,}" if search.sqft_min else "")
            _pick(self.lot, search.lot_min_acres)
            self.year.setText(str(search.year_min) if search.year_min else "")
            _pick(self.listed, search.listed_within_days)
        finally:
            self._loading = False
        self.note.setText(
            "Left empty, the highest price is what you can afford in each town"
            f"{affordable_note}, after its usual % over asking, plus 10% so near misses show. "
            "RentCast’s listings don’t say whether a home has a pool, air conditioning, a garage "
            "or a yard: lot size is the closest to a yard. Check those on the listing itself."
        )

    def value(self) -> HomeSearch:
        def dec(box: QComboBox) -> Decimal | None:
            v = box.currentData()
            return Decimal(str(v)) if v is not None else None

        days = self.listed.currentData()
        return HomeSearch(
            types=tuple(t for t, box in self.types.items() if box.isChecked()),
            price_min=_money(self.price_min.text()),
            price_max=_money(self.price_max.text()),
            beds_min=dec(self.beds),
            baths_min=dec(self.baths),
            sqft_min=_whole(self.sqft.text()),
            lot_min_acres=dec(self.lot),
            year_min=_whole(self.year.text()),
            listed_within_days=int(days) if days is not None else None,
        )
