<p align="center">
  <img src="docs/monty.png" width="180" alt="Monty, pyggy's mascot: a piggy-bank pig coiled in a python's body, with a coin dropping into the slot">
</p>

<h1 align="center">pyggy</h1>

An open-source, **local-first** personal finance desktop app for Windows, macOS and Linux.

pyggy brings your bank, card, brokerage and retirement accounts into one native window that
answers:

- How much am I really saving?
- Where does my money go?
- Am I on track to retire, and when could I quit?
- What home can I afford without derailing retirement?

> **Status:** early, pre-release versions. Every designed tab works: Finances, This month,
> Where it went, Retirement, Investments, When to quit, Goals, Home, Suggestions, Accounts,
> Connections and Settings. Two people can each link their own banks with their own Plaid keys,
> and see Together or each person's view, with joint accounts counted once.

**[Download pyggy](https://github.com/salarchitetto/pyggy/releases)**: double-click to
install, no terminal needed. When it opens, pick **Explore the sample household** to look around
safely (nothing is sent anywhere).

That's **Monty** up top, pyggy's mascot: a piggy-bank pig with a python's coiled body. Monty shows
up around the app too: asleep until you unlock pyggy, catching a coin for each finished setup
page, and celebrating when you've sorted the last purchase waiting for review.

## Screenshots

All from the made-up sample household that ships with the app (**Explore the sample household**
on first run, or `uv run pyggy --demo`).

<p align="center">
  <img src="docs/screenshots/today-light.png" width="900" alt="Today: net worth, what's left to spend this month, what changed lately, your holdings and what needs you">
</p>

<table>
  <tr>
    <td><img src="docs/screenshots/finances-dark.png" alt="Finances in dark mode: net worth over time, spending against the month's budget, and where your pay went"><br><b>Finances</b>, in dark mode: where your pay went</td>
    <td><img src="docs/screenshots/this-month.png" alt="This month: spending by category against a usual month, and bills still to come"><br><b>This month</b>: on pace, by category, bills to come</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/where-it-went.png" alt="Where it went: a year of spending by category"><br><b>Where it went</b>: the year by category, every purchase</td>
    <td><img src="docs/screenshots/retirement.png" alt="Retirement: invested so far against your plan, with a projection"><br><b>Retirement</b>: plan against actual, what goes in each month</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/investments.png" alt="Investments: holdings, gains and what you own by fund"><br><b>Investments</b>: holdings and how they moved</td>
    <td><img src="docs/screenshots/home-by-town.png" alt="Buy a home: towns compared by monthly cost, and homes for sale within your limit"><br><b>Buy a home</b>: towns compared, homes within your limit</td>
  </tr>
</table>

## Download and install

Go to the [latest release](https://github.com/salarchitetto/pyggy/releases) and pick the
file for your computer:

| Your computer | Download | Then |
|---|---|---|
| **Windows** 10 or 11 | `Pyggy-Setup-<version>.exe` | Double-click it and follow the steps. No administrator password needed. Pyggy appears in the Start menu. |
| **Mac** with Apple silicon (M1 or newer), macOS 12+ | `Pyggy-<version>.dmg` | Double-click it, then drag **Pyggy** onto **Applications**. |
| **Linux**: Ubuntu, Debian, Mint, Pop!_OS (22.04 or newer) | `pyggy_<version>_amd64.deb` | Double-click it and click **Install** in the Software app. |
| **Linux**: any other distribution | `pyggy-<version>-x86_64.AppImage` | Right-click → Properties → allow running as a program, then double-click. |

**The first time you open it**, your computer may warn you. These free builds aren't signed with
paid Apple or Microsoft certificates, so the warning isn't specific to pyggy:

- **Windows** ("Windows protected your PC"): click **More info**, then **Run anyway**.
- **Mac** ("Apple could not verify…"): open **System Settings → Privacy & Security**, scroll down
  and click **Open Anyway** next to Pyggy. You only do this once.

To check a download hasn't been tampered with, compare it against `SHA256SUMS.txt` on the release
page.

**Updates.** From 0.6.0 on, Pyggy checks GitHub for a new version once a day and offers it on a
card. Nothing installs until you click. Every update is checked against a signature made with
the maintainer's own key (built into the app), and your data is backed up first. If anything
goes wrong, the old version and your data are put back. Windows, Mac and AppImage installs
update themselves; `.deb` and source installs get a link to the download page. You can turn the
check off in **Settings**. Coming from 0.5.x? Install 0.6.0 by hand once. Intel Macs and ARM Linux builds aren't available yet; you can
[run from source](#run-from-source) on those.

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
| **RentCast** | Homes for sale in the towns you watch (Home tab) | An **API key** from your own RentCast account | [RentCast API](https://www.rentcast.io/api) · [Get your key](https://app.rentcast.io/app/api) | Free plan: 50 requests a month. RentCast asks for a card even for the free plan and charges past 50, so pyggy stops at 40 in any 31 days and the limit can't be set above 50. You're never charged. **Search all towns** on Buy a home uses one request per town |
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

### Two people

A household can have two people, each with their own Plaid developer account and keys, so each
gets their own 10 logins. Add the second person in setup (**Add another person**) or later in
**Connections → Add another person**. Each bank sign-in is saved with the keys of the person who
linked it.

- **Linked your partner's bank with your own keys?** On **Connections → Plaid → Linked banks**,
  the **Whose** menu on each bank sets whose it is: either person, or Joint. Every tab follows
  it, and new accounts at that bank do too. Account by account, use the **Accounts** tab.

- A **Together / name** switch beside each tab's title shows everything, or one person's
  accounts plus their share of joint ones (half unless you change it in Settings). The two
  views always add up to Together.
- When both people link the same joint account, pyggy asks whether it's the same account and
  counts it once until you answer.
- A purchase from a joint account can be moved to one person, and a goal can belong to one
  person or both.

### No keys at all

- **Import transactions:** **Accounts → Import transactions…** reads a bank's CSV or
  OFX/QFX download. Importing the same file twice adds nothing.
- **Type in balances:** **Accounts → Add by hand** for anything you can't link (a house, a car,
  a 401(k) your employer won't connect).
- **Net-worth history:** **Accounts → Import net-worth history…** reads a spreadsheet.

## Principles

- **Native window.** No browser UI, no local web server, no Electron, no embedded webview.
- **Your data stays on your computer.** Encrypted local database (SQLCipher). No telemetry, no
  cloud, no accounts. The only request pyggy makes on its own, beyond the services you set up,
  is the once-a-day update check to GitHub. It sends only the app version and your operating
  system, and you can turn it off in Settings.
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

## Build the downloads yourself

The [Build downloads](.github/workflows/build.yml) workflow builds and self-tests all of them on
GitHub's machines. Pushing a version tag (`v1.2.3`) attaches them to that release. To build the
Linux ones locally:

```sh
packaging/linux/build_appimage.sh     # -> dist/pyggy-<version>-x86_64.AppImage
packaging/linux/build_deb.sh          # -> dist/pyggy_<version>_amd64.deb
./dist/pyggy-*-x86_64.AppImage --self-test
```

The script runs PyInstaller (one-folder) and checks the frozen app's encrypted database and
keychain access. It bundles third-party licences, then packs everything with `appimagetool`
(downloaded once to `~/.cache/pyggy-build`). The AppImage's runtime has FUSE built in, so it
doesn't need `libfuse2`. Where FUSE isn't available at all, run it with
`APPIMAGE_EXTRACT_AND_RUN=1`.

## License

MIT. See [LICENSE](LICENSE). pyggy uses Qt for Python (PySide6) under the LGPL v3. See
`packaging/LICENSES-3RDPARTY/`. Fonts: Figtree, under the SIL Open Font License.
