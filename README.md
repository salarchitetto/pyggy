<p align="center">
  <img src="src/pyggy/ui/design/mascot/monty.svg" width="180" alt="Monty, pyggy's mascot: a pig-headed python coiled up like a stack of coins">
</p>

<h1 align="center">pyggy</h1>

An open-source, **local-first** personal finance desktop app. Linux first; Windows and macOS
builds come later.

pyggy brings your bank, card, brokerage and retirement accounts into one native window that
answers:

- How much am I really saving?
- Where does my money go?
- Am I on track to retire, and when could I quit?
- What home can I afford without derailing retirement?

> **Status:** early development, not yet released. Every designed tab works: Finances, This
> month, Where it went, Retirement, Investments, When to quit, Goals, Home, Suggestions,
> Accounts, Connections and Settings. First run and CSV/OFX import work, and so do CSV and PDF
> export.

Try it with a made-up household (nothing is sent anywhere): `uv run pyggy --demo`

That's **Monty** up top, pyggy's mascot: a pig-headed python coiled up like a stack of coins.

## You bring your own keys

pyggy has **no server and no accounts**. It never proxies your data through anything we run.
To pull in live data, **you create your own free account with each service and paste your own
key into pyggy** (**Connections** tab).

Your keys never leave your computer and are only ever stored in your operating system's own
protected password store:

- **Linux:** Secret Service (GNOME Keyring, KWallet or KeePassXC), unlocked when you log in.
- **macOS:** your login Keychain, not synced to iCloud.
- **Windows:** Credential Manager, saved for this computer only (never roamed to other
  machines), protected by Windows under your login.

pyggy refuses plain-text or file-based keyring backends. If no protected store is available, it
keeps keys in memory for that session only. Keys are never written to the database, a config
file, a log, a backup or an export, and they're removed from any error message. See
[SECURITY.md](SECURITY.md).

Every connection is optional. Without any keys you can still import your bank's CSV or OFX/QFX
files, and type in balances, prices and homes yourself.

| Service | What pyggy uses it for | What you need to provide | Where to get it | Cost |
|---|---|---|---|---|
| **Plaid** | Bank, card and loan balances and transactions | A **client ID** and **secret** from your own Plaid developer account | [Sign up](https://dashboard.plaid.com/signup) · [Pricing and Trial plan](https://plaid.com/pricing/) · [Sandbox (test banks)](https://plaid.com/docs/sandbox/) | Sandbox is free. Real banks: the free Trial plan covers 10 bank logins for the life of your account |
| **RentCast** | Homes for sale in the towns you watch (Home tab) | An **API key** from your own RentCast account | [RentCast API](https://www.rentcast.io/api) · [Get your key](https://app.rentcast.io/app/api) | Free plan: 50 requests a month. pyggy stops at 40 per rolling 31 days unless you raise the limit |
| **Tiingo** | Daily prices for the funds and stocks you hold | An **API token** from your own Tiingo account | [Get your token](https://www.tiingo.com/account/api/token) · [Pricing](https://www.tiingo.com/about/pricing) | Free plan is enough for personal use |
| **FRED** (St. Louis Fed) | The weekly 30-year mortgage rate (Home tab) | An **API key** from your own FRED account | [About FRED API keys](https://fred.stlouisfed.org/docs/api/api_key.html) · [Request a key](https://fredaccount.stlouisfed.org/apikeys) | Free |
| **Zillow Research** | Typical home values by town (Home tab) | **Nothing.** The public file needs no key | [Zillow Research data](https://www.zillow.com/research/data/) | Free; credited wherever it's shown |

### Linking banks with Plaid

1. [Create a free Plaid developer account](https://dashboard.plaid.com/signup) and copy the
   client ID and the **Sandbox** secret from the Keys page.
2. In pyggy, open **Connections → Plaid**, choose **Sandbox**, paste both and click **Test and
   save**. pyggy tests the keys before saving them; if Plaid rejects them, your old keys stay.
3. Click **Add Sandbox test bank** to try it with Plaid's fake banks.
4. For your real banks, ask Plaid for the free **Trial** plan, then switch pyggy to
   **Production**, paste your Production secret and click **Link a bank…**. You sign in on
   Plaid's page in your browser, so pyggy never sees your bank password.

The Trial plan allows **10 bank logins for the lifetime of your Plaid account**, and removing a
bank doesn't give one back. pyggy counts them for you and uses **Reconnect** (free) to fix a
broken login instead of using up a new one.

### No keys at all

- **Import transactions:** **Accounts → Import transactions…** reads a bank's CSV or
  OFX/QFX download. Importing the same file twice adds nothing.
- **Type in balances:** **Accounts → Add by hand** for anything you can't link (a house, a car,
  a 401(k) your employer won't connect).
- **Net-worth history:** **Accounts → Import net-worth history…** reads a spreadsheet.

## Principles

- **Native window.** No browser UI, no local web server, no Electron, no embedded webview.
- **Your data stays on your computer.** Encrypted local database (SQLCipher). No telemetry, no
  cloud, no accounts.
- **Bring your own keys.** See above. Nothing goes through a server we run, and pyggy never
  scrapes listing sites.
- **Not financial advice.** Every estimate is labelled "est." and every number shows when its
  data was fetched.

## Data that ships with the app

- IRS contribution limits and tax brackets (2025–2027)
- New Jersey town property-tax rates (2025)
- Federal Reserve Survey of Consumer Finances (2025) for the peer comparison
- **When to quit**: 15 countries. The list is International Living's 2027 index top 10 plus five
  more. Cost of living uses World Bank price levels (2025, CC BY 4.0). The stay rules were last
  checked Dec 2026 from published summaries, **not with consulates**, so check with the consulate
  before relying on them.

## Run from source

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run pyggy          # your own data (opens First run the first time)
uv run pyggy --demo   # the made-up household
```

## Develop

```sh
uv run pytest              # tests
uv run ruff check .        # lint
uv run ruff format .       # format
uv run mypy                # types
uv run lint-imports        # architecture rules (finance_core stays pure)
uv run pre-commit install  # secret / real-data guards and tests on every commit
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [DECISIONS.md](DECISIONS.md).

Refreshing the bundled reference data (`scripts/update_reference_data.py`) needs a free
[Census API key](https://api.census.gov/data/key_signup.html) for the county figures. This is
for maintainers only; app users never need it.

## Build a Linux AppImage

```sh
packaging/linux/build_appimage.sh     # -> dist/pyggy-<version>-x86_64.AppImage
./dist/pyggy-*-x86_64.AppImage --self-test
```

The script runs PyInstaller (one-folder) and checks the frozen app's encrypted database and
keychain access. It bundles third-party licences, then packs everything with `appimagetool`
(downloaded once to `~/.cache/pyggy-build`). Running an AppImage needs `libfuse2`
(`sudo apt install libfuse2t64` on Ubuntu 24.04+).

To run a downloaded build: `chmod +x pyggy-*.AppImage`, then run it.

## License

MIT. See [LICENSE](LICENSE). pyggy uses Qt for Python (PySide6) under the LGPL v3. See
`packaging/LICENSES-3RDPARTY/`. Fonts: Figtree, under the SIL Open Font License.
