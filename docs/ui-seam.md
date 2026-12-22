# Replacing the UI (for the Claude Design hand-off)

The current UI is deliberately bare. A new design can replace it without touching storage or
maths. The pieces:

| Layer | Where | Rule |
|---|---|---|
| Calculations | `src/finance_core/` | Pure Python, `Decimal` money. Never imports Qt. |
| Screen data | `src/pyggy/viewmodels/` | Plain dataclasses (`AppSnapshot`, `AccountRow`, `TxnRow`, …) plus formatting helpers (`format.money`, `format.as_of`). Never imports Qt. |
| Widgets | `src/pyggy/ui/pages/*.py` | One `TabPage` per tab: build widgets in `__init__`, fill them in `show_snapshot(snapshot, ui)`. |
| Styling | `src/pyggy/ui/theme.py` | The only place colours, fonts and styles live. |
| Tab list | `src/pyggy/ui/registry.py` | `TabSpec(id, title, PageClass, toggleable)`. |

How data reaches a tab:

1. `MainWindow.refresh()` builds an `AppSnapshot` on a worker thread (`viewmodels.snapshot`).
2. Each visible `TabHost` calls `page.show_snapshot(snapshot, UiState(hide_amounts=...))`.
3. If a page raises an exception, its `TabHost` shows an error panel in its place, and the rest
   of the app keeps working.
4. Pages change data only through `window.write(fn)`, which runs `fn(db)` off the UI thread and
   then refreshes.

Every number shown must display its as-of time (use `format.as_of`) and respect
`ui.hide_amounts` (pass `hidden=` to `format.money`).
