# pyggy

An open-source, **local-first** personal finance desktop app for Windows, macOS and Linux.

pyggy turns your bank, card, brokerage and retirement accounts into one dashboard that answers:
how much am I really saving, where does my money go, am I on track to retire, and what home can
I afford without derailing retirement?

> **Status:** early development. Bare-bones app shell with the demo household, review queue,
> transactions, accounts, profile and backups. The main tabs and Plaid are next.

Try it: `uv run pyggy --demo`

## Linking banks (Plaid, with your own keys)

1. Create a free developer account at dashboard.plaid.com. Sandbox keys (fake banks) work right away.
2. In pyggy: **Connections** → paste your client ID and secret → **Test keys**.
3. Sandbox: **Add Sandbox test bank**. Real banks: switch to Production (apply for Plaid's free
   Trial plan first) and click **Link a bank…**. The bank sign-in opens in your browser on Plaid's site.

The free Trial plan allows **10 bank logins for the lifetime of your Plaid account**, and removing a
bank doesn't give one back. pyggy counts them and uses **Reconnect** (free) to fix broken logins.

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

## Build a Linux AppImage

```sh
packaging/linux/build_appimage.sh     # -> dist/pyggy-<version>-x86_64.AppImage
./dist/pyggy-*-x86_64.AppImage --self-test
```

The script runs PyInstaller (one-folder), checks the frozen app's encrypted database and keychain
access, bundles third-party licences, then packs it with `appimagetool` (downloaded once to
`~/.cache/pyggy-build`). Running an AppImage needs `libfuse2` (`sudo apt install libfuse2t64` on
Ubuntu 24.04+). Windows and macOS packaging comes later.

## First launch of a downloaded build

Releases are not signed with a paid certificate, so the OS asks once:

- **macOS:** open the app, then go to *System Settings → Privacy & Security* and click **Open Anyway**.
- **Windows:** on the SmartScreen prompt, click **More info → Run anyway**.
- **Linux:** `chmod +x pyggy-*.AppImage` and run it.

## License

MIT. See [LICENSE](LICENSE). pyggy uses Qt for Python (PySide6) under the LGPL v3. See
`packaging/LICENSES-3RDPARTY/`.
