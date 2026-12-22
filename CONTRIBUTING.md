# Contributing to pyggy

Thanks for helping! A few ground rules keep the project safe and maintainable.

## Never commit real financial data or secrets

- Use the **fictional demo household** for development and screenshots.
- Data files (`.csv`, `.xlsx`, `.ofx`, `.qfx`, `.db`, ...) may only live in `tests/fixtures/`,
  `demo/` or `src/reference_data/`, and must be fictional or public.
- Run `uv run pre-commit install` once. The hooks block secrets, Plaid tokens, account-number-like
  digit runs and stray data files.

## Architecture rules

- All calculations live in `src/finance_core`. It is **pure Python**: no Qt, database, network or
  `pyggy` imports (CI enforces this with `import-linter`).
- Money is always `decimal.Decimal`, never `float`. Convert to `float` only when drawing a chart.
- Every result shown to a user carries an **as-of time**, and estimates carry their assumptions.
- History is append-only: syncs add snapshots, they never overwrite.
- Each tab is isolated, so an exception in one tab must not crash the app.

## Workflow

1. Read `DECISIONS.md` before proposing a change to behaviour or maths.
2. Add tests: unit tests for `finance_core`, `pytest-qt` smoke tests for UI.
3. Make sure `pytest`, `ruff check`, `ruff format --check`, `mypy` and `lint-imports` pass.
4. Keep pull requests small and describe the user-visible effect.

## Adding a connector

Implement the `Connector` protocol in `src/pyggy/connectors/` and return normalised records.
Connectors never write to the database themselves. Users must supply their own keys, and paid
services need a maintainer's sign-off first.
