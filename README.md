# pyggy

An open-source, **local-first** personal finance desktop app for Windows, macOS and Linux.

pyggy turns your bank, card, brokerage and retirement accounts into one dashboard that answers:
how much am I really saving, where does my money go, am I on track to retire, and what home can
I afford without derailing retirement?

> **Status:** early development (M0 scaffold). Not usable yet.

## Principles

- **Native window.** No browser UI, no local web server, no Electron.
- **Your data stays on your computer.** Encrypted local database (SQLCipher). No telemetry, no cloud, no accounts.
- **Bring your own keys.** You use your own Plaid, Tiingo and FRED keys. Nothing goes through a server we run.
- **Not financial advice.** Every estimate is labelled and every number shows when its data was fetched.

## Run from source

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run pyggy
```

## Develop

```sh
uv run pytest              # tests
uv run ruff check .        # lint
uv run ruff format .       # format
uv run mypy                # types
uv run lint-imports        # architecture rules (finance_core stays pure)
uv run pre-commit install  # secret / real-data guards on every commit
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [DECISIONS.md](DECISIONS.md).

## First launch of a downloaded build

Releases are not signed with a paid certificate, so the OS asks once:

- **macOS:** open the app, then go to *System Settings → Privacy & Security* and click **Open Anyway**.
- **Windows:** on the SmartScreen prompt, click **More info → Run anyway**.
- **Linux:** `chmod +x pyggy-*.AppImage` and run it.

## License

MIT. See [LICENSE](LICENSE). pyggy uses Qt for Python (PySide6) under the LGPL v3. See
`packaging/LICENSES-3RDPARTY/`.
