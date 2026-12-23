"""Settings, Assistant (canvas "Settings" note on the Assistant page).

Where it runs; what it can read (single purchases); how long past chats are kept, and deleting
them; and what it can't do. There are no cloud models, so there are no keys and nothing is
sent anywhere.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QMessageBox, QVBoxLayout

from pyggy.assistant import session
from pyggy.assistant.providers import PROVIDERS, provider
from pyggy.ui.assistant_widgets import model_name
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, ToggleSwitch, button, label

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow
    from pyggy.viewmodels.snapshot import AppSnapshot

KEEP_LABELS = {
    "forever": "Until I delete them",
    "30 days": "For 30 days",
    "until quit": "Until I quit Pyggy",
}


class AssistantSettingsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.settings = session.AssistantSettings()
        self._loading = False
        lay = scroll_body(self)
        self.summary = Summary()
        self.summary.setText(
            "The assistant runs on this computer only. It reads your figures, never changes "
            "anything without your OK, and never trades."
        )
        lay.addWidget(self.summary)

        on = Card("Assistant")
        row = QHBoxLayout()
        self.enabled = ToggleSwitch(False, "Assistant")
        self.enabled.toggled.connect(lambda v: self._save(enabled=v))
        row.addWidget(self.enabled)
        row.addWidget(
            label("Adds the Assistant tab and an “Ask about this” button on your money tabs"), 1
        )
        on.body.addLayout(row)
        lay.addWidget(on)

        where = Card("Where it runs")
        self.current = label("", wrap=True)
        where.body.addWidget(self.current)
        self.found = QVBoxLayout()
        where.body.addLayout(self.found)
        where.body.addWidget(button("Look for models again", self._look))
        from pyggy.ui.assistant_download import BuiltinChoice

        where.body.addWidget(BuiltinChoice(window))
        where.body.addWidget(button("Use the built-in model", self._use_builtin))
        where.body.addWidget(button("Remove the download", self._remove_download))
        lay.addWidget(where)

        reads = Card("What it can read")
        r1 = QHBoxLayout()
        self.purchases = ToggleSwitch(True, "Single purchases")
        self.purchases.toggled.connect(lambda v: self._save(single_purchases=v))
        r1.addWidget(self.purchases)
        r1.addWidget(
            label("Single purchases: merchant, date and amount. Off: only totals by category."),
            1,
        )
        reads.body.addLayout(r1)
        reads.body.addWidget(
            label(
                "It always reads the figures on your tabs: balances, spending by category, "
                "holdings, goals and your plan. Your profile’s “Not right” lines are left out.",
                muted=True,
                wrap=True,
            )
        )
        lay.addWidget(reads)

        keep = Card("Keep past chats")
        k = QHBoxLayout()
        k.addWidget(label("In Pyggy’s database, on this computer"))
        self.keep = QComboBox()
        for key, text in KEEP_LABELS.items():
            self.keep.addItem(text, key)
        self.keep.currentIndexChanged.connect(
            lambda _i: self._save(keep_chats=str(self.keep.currentData()))
        )
        k.addWidget(self.keep)
        k.addStretch()
        keep.body.addLayout(k)
        keep.body.addWidget(button("Delete all chats", self._delete_all))
        lay.addWidget(keep)

        cant = Card("What it can’t do")
        for line in (
            "It never trades or moves money.",
            "It changes nothing without your OK. Such as a budget: you’ll see the change and a "
            "button first.",
            "It doesn’t do the math. Pyggy works out every figure.",
            "It never sends anything off this computer.",
        ):
            cant.body.addWidget(label(line, wrap=True))
        lay.addWidget(cant)
        lay.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self._loading = True
        self.settings = session.AssistantSettings.from_raw(snapshot.assistant)
        s = self.settings
        self.enabled.setChecked(s.enabled)
        self.purchases.setChecked(s.single_purchases)
        self.keep.setCurrentIndex(max(0, self.keep.findData(s.keep_chats)))
        p = provider(s.provider) if s.provider else None
        self.current.setText(
            f"Now: {model_name(s.model)} ({s.model}) in {p.label if p else '?'}."
            if s.model
            else "No model chosen yet."
        )
        self._loading = False
        if not getattr(self, "_looked", False):
            self._looked = True
            self._look()

    def _save(self, **changes: Any) -> None:
        if self._loading:
            return
        new = session.AssistantSettings.from_raw({**self.settings.to_raw(), **changes})
        self.settings = new
        self.window_ref.write(
            lambda db: session.save_settings(db, new), "Assistant settings saved."
        )

    def _look(self) -> None:
        self.window_ref.background.run(session.find_local, self._found, lambda _m, _d: None)

    def _found(self, found: dict[str, list[str]]) -> None:
        while self.found.count():
            item = self.found.takeAt(0)
            if item is None:
                continue
            if item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
            elif item.layout() is not None:
                lay = item.layout()
                while lay is not None and lay.count():
                    sub = lay.takeAt(0)
                    if sub is not None and sub.widget() is not None:
                        sub.widget().deleteLater()  # type: ignore[union-attr]
        local = [p for p in PROVIDERS if p.base_url]
        for p in local:
            models = found.get(p.id)
            if models is None:
                self.found.addWidget(label(f"{p.label} isn’t open.", muted=True))
                continue
            self.found.addWidget(
                label(f"{p.label} is running: {len(models)} models found.", name="cardTitle")
            )
            for m in models[:10]:
                row = QHBoxLayout()
                row.addWidget(label(m))
                row.addStretch()
                row.addWidget(
                    button(
                        "Use this one",
                        functools.partial(self._save, provider=p.id, model=m, enabled=True),
                    )
                )
                self.found.addLayout(row)

    def _use_builtin(self) -> None:
        from pyggy.assistant import download as dl

        if not dl.is_ready():
            self.window_ref.notify("Download the built-in model first.")
            return
        self._save(provider="builtin", model=dl.BUILTIN_MODEL.name, enabled=True)

    def _remove_download(self) -> None:
        from pyggy.assistant import download as dl
        from pyggy.ui.assistant_download import controller

        ok = QMessageBox.question(
            self, "Remove the download?", "The built-in model is deleted from this computer."
        )
        if ok != QMessageBox.StandardButton.Yes:
            return
        controller(self.window_ref).cancel()
        dl.remove()
        if self.settings.provider == "builtin":
            self._save(model="")
        self.window_ref.notify("The built-in model was removed.")

    def _delete_all(self) -> None:
        ok = QMessageBox.question(
            self,
            "Delete all chats?",
            "Every past chat is deleted from this computer. This can’t be undone.",
        )
        if ok != QMessageBox.StandardButton.Yes:
            return

        def work(db: Any) -> None:
            from pyggy.storage.repos import chats

            chats.delete_all(db)

        self.window_ref.write(work, "All chats deleted.")
