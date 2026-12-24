# Decisions log

Read this before asking a question, so nothing is asked twice. Newest first within each date.

## 2026-12-21 (round 5: the design arrives)

- **Retirement and Investments decisions** (made by Claude; one to confirm):
  - **To confirm with the user — "Savings rate" on Retirement:** the design defines it as (invested from checking + 401(k)) ÷ (take-home + 401(k)), i.e. the share of pay invested. Decision 13 defined a broader savings rate (take-home − real spending + payroll contributions). The Retirement tile and summary follow the design ("You're investing X of your pay"); decision 13's figure remains available for other screens.
  - *Inflation:* the design's notes say 3%; the app uses decision 14's 2.5% and prints whatever value is set.
  - *Retirement views 2–4* show tax-advantaged accounts (pre-tax, Roth, HSA). Investments shows every investment account.
  - *Plan vs actual:* the imported spreadsheet tracks net worth, so "Against plan" compares net worth. The projection band (5–9%) is of invested money.
  - *Peers:* net worth only (Fed SCF 2025). Invested and savings-rate peers need Vanguard data, which isn't included yet.
  - *"$ paid"* entries are saved (setting `entered_costs`) and shared by both tabs. Test prices are never saved.
  - *RSU what-if* reads a grant from setting `rsu` (shares, years, first year, vested years, price, shares outstanding). The grant entry form is part of the Settings restyle.
- **Home decisions** (made by Claude, routine):
  - Assumptions keep decision 16's values (insurance 0.35%, PMI 0.5%, upkeep 1%, closing 3%) even though the design's sample shows 0.45% and 0.55%. The values are displayed in "What this assumes".
  - Home price, rent and running costs rise 3% a year (the design's assumption). Retirement impact uses 7% growth in today's dollars.
  - Calculator sliders are saved (setting `home`) between sessions. Towns live in setting `towns` (name, state, county, optional price, tax rate, commute, typical % over asking). Listings come from RentCast (capped), file import or manual entry; a pasted link is stored with the listing.
  - The household's cost is shown with the user's share where a partner shares costs. Rent now is the typical monthly Rent category.
  - Selling investments to close a cash gap estimates federal LTCG at the household's bracket on the taxable account's gain share. State tax isn't included yet.
- **Scope widened by the user:** "wire everything else up as well", meaning every designed tab is built, not just the MVP four. This supersedes the post-MVP list in decision 30 for the tabs the canvas designs (This month, Where it went, Goals, Suggestions; the Assistant only when local AI is on).
- **Finances decisions** (made by Claude, routine):
  - *Charts* are drawn with QPainter (not pyqtgraph) to match the design exactly: 3 px rounded bar tops, horizontal rules only, the hover line, a tooltip beside the point, and month columns lined up with the table.
  - *Budgets:* per category, defaulting to the median of the last 12 complete months ("typical month, est.") until the user sets one (stored in settings `budgets`). The tile and category table are "before repayments", as spec item 3 requires. Uncategorized spending is never folded into "Everything else".
  - *Pace:* spent so far + the average spent in the rest of the month over the last 6 complete months (est.). A straight-line projection would mark every month over budget the day rent is paid. The pace clause is dropped before day 5, as the template says.
  - *Bills:* repeating payees, at least 3 payments, monthly (same day of month) or yearly. Rent paid by ACH or check is one series. Card payments are matched to their card and use the latest statement amount. Utilities use the median of the last 3. A bill missing two cycles is "stopped"; one missed cycle rolls forward.
  - *Cash flow "Left over"* = take-home − real spending − invested from checking (the 401(k) is shown, but it comes out before take-home).
- **Design source:** the Claude Design canvas "Pyggy interface" (pages Hearth, First run and states, Design system, Themes; "Directions A and B" rejected) plus `pyggy-tokens.json`, now at `src/pyggy/ui/design/pyggy-tokens.json`. The summary-sentence templates in the canvas notes are followed word for word. The canvas is read-only for us.
- **Tokens win over the screen CSS** for sizes and corners: 12 px cards, tiles and summary; 9 px buttons, switches, sidebar and tooltips; 6 px labels; 3 px bar tops; tab title 22, card title 15, lead figure 38, tile figure 29. *Why:* the user's choice; the tokens file and the Design-system page agree with each other, and `hearth.css` was an earlier pass. Colours already match exactly across all 6 themes × light/dark.
- **Selected sidebar item:** the `hero` colour with white text, as the tokens describe. *Why:* the user's choice.
- **Tokens additions** (missing from the file; added in our copy, with a note): `heroink` = `#FFFFFF` in every theme (text on the lead tile), and `sidebar_item_small` = 32.
- **Review queue home:** transaction tagging and category fixes move into **Where it went** (the design's transaction list with category menus and "guessed category" checks) and first run's "Check them" step. Until Where it went is built, the current Review tab stays, restyled. *Why:* the user's choice; the design has no Review tab.
- **First run is in the MVP**, built after the four main tabs and replacing the plain profile form. *Why:* the user's choice.
- **Unbuilt tabs** (This month, Where it went, Goals, Suggestions, Assistant) stay out of the sidebar until they exist. The Assistant only ever appears when local AI is on.
- **Font:** Figtree (SIL OFL 1.1) is bundled with the app, with tabular figures (`tnum`) set on the app font.

## 2026-12-21 (round 4: home data and sequencing)

- **Reference data decisions** (made by Claude, routine):
  - *IRS 2025–2027 figures* were transcribed from the official Rev. Procs. and Notices (2024-40, 2025-32, 2026-35; Notices 2024-80, 2025-67, 2026-66; HSA Rev. Procs. 2024-25, 2025-19, 2026-24). `verify-irs` confirmed all 180 figures appear in those PDFs. The 2025 standard deduction uses the OBBBA-amended amounts (15,750 / 31,500 / 23,625). A year whose figures aren't published yet uses the latest published year, labelled as an estimate.
  - *Tax scope:* federal brackets, capital gains stacked on ordinary income, and NIIT only. No credits, AMT or state income tax; the app labels results as estimates.
  - *NJ property tax* uses the **effective** rate (per $100 of market value), never the general rate (which applies to assessed value). Towns are matched by name and county, plus the type word ("Township", "City") when two towns share a name. Winfield Township's ~23% is a genuine outlier (mutual housing).
  - *County rates* (outside NJ) need a free Census API key for the update script, because the Census API now refuses keyless requests. The dataset will be built once a maintainer adds a key. Until then, non-NJ towns use a rate the user enters.
  - *Peers:* the Fed's published SCF 2025 medians and means by age are the headline figures. Percentiles (10th–95th) are computed from the public extract and labelled as computed; they match the published medians within 0.61%.
  - *Vanguard How America Saves* is not included. Its site blocks automated access, so it needs manual transcription. Peer comparisons are post-MVP.
- **Screens wait for the user's design.** Until then, build what doesn't depend on it: data connectors, reference data, CSV/OFX import, and the `finance_core` calculations behind Retirement, Investments and Home, all tested without screens. The Finances layout check-in is deferred. *Why:* the user's call; the UI will come from Claude Design.
- **No scraping, confirmed.** No Zillow (or other listing-site) scraper, now or "on a backend". *Why:* the user's own principle; Zillow's terms forbid it, the project is open source, there's no backend, and anti-bot measures make it unreliable. Zillow's official API (Bridge) is gated to brokerages/MLS partners.
- **Home values: Zillow Research public data.** Typical home value by town/ZIP comes from Zillow Research's downloadable ZHVI CSVs ("free for public use… with attribution"). The files are downloaded on the user's machine, cached, and shown as "Source: Zillow Research, as of …". They are not committed to the repo.
- **Listings: RentCast with the user's own key, hard-capped.** At most **40 requests in any rolling 31-day window** (below the free 50/month). Each request is counted *before* it's sent and counts even if it fails, and requests past the cap are refused. The cap can only be raised by the user. Searches are cached per town for 7 days, and one request returns up to 500 listings. *Why:* RentCast bills overage automatically; it does not stop at the limit. The user said "make sure we don't go over the limit."
- **Redfin over-asking data** only if its terms allow it. Otherwise "typical % over asking" stays a per-town setting.

## 2026-12-21 (round 3)

- **M6 Plaid decisions** (made by Claude, routine unless noted):
  - *Hosted Link is justified:* Plaid says to use it "only when Plaid Link SDKs cannot be used". Its SDKs need a webview or a page served from a local server, and pyggy allows neither, so this case qualifies. The app opens the link in the system browser, then polls `/link/token/get` every 3 s (up to 30 min) instead of using a redirect or webhook.
  - *Plaid calls:* a small httpx client rather than the official SDK. Calls are limited to `/link/token/create|get`, `/item/public_token/exchange`, `/accounts/get`, `/transactions/sync`, `/investments/holdings/get` and `/investments/transactions/get`, plus `/sandbox/public_token/create` in Sandbox. `/accounts/balance/get`, `/…/refresh` and `/item/remove` are never called. A test asserts the paid balance endpoint is never hit.
  - *Link token:* `products=["transactions"]`, `required_if_supported_products=["investments","liabilities"]`, `transactions.days_requested=730`. Update mode sends `access_token` with no products. `client_user_id` is a random id, never personal data.
  - *Keys:* client ID, per-environment secrets (sandbox and production) and access tokens are stored only in the OS keychain. The database stores the environment and Item ids, never tokens (a test checks this).
  - *Slot counter:* counts each new Production Item and never decreases. Linking in Production asks for confirmation and shows "N of 10 used" and the banks already linked, pointing to Reconnect for repairs. At 10 it warns that more logins need a paid Plaid plan; the user decides.
  - *Investment history:* full 24 months on every sync for the first 7 days after linking (Plaid may still be loading it), then the last 45 days. `PRODUCT_NOT_READY` is shown as "still loading", not as an error.
  - *Errors:* login problems (`ITEM_LOGIN_REQUIRED` etc.) mark the bank "Sign-in needed" and prompt for Reconnect. One bank failing never stops the others. A `/transactions/sync` mutation during paging restarts from the saved cursor, up to 3 times. The cursor is saved in the same database transaction as the data.
  - *Refresh semantics:* F5 / Sync now syncs banks and then recalculates. After the user edits something, the app only recalculates.
  - *Tray and start-at-login:* both off by default. Start-at-login launches `--real --tray`. If no tray is available (GNOME without the AppIndicator extension), the options are disabled with an explanation.
  - *Liabilities details* (`/liabilities/get`: APRs, minimum payments) are not fetched yet. Loan and card balances already come from `/accounts/get`. To be added when a tab needs them.
- **M5 shell decisions** (made by Claude, routine):
  - *Demo database:* changed from in-memory to a throwaway **encrypted temp file**, deleted when the app quits. Background threads need their own connections, and separate connections can't share an in-memory database. It still never touches real data.
  - *Threading:* every task (refresh, writes, imports, backups) opens its own database connection on a worker thread. The UI thread never runs SQL.
  - *Tabs in the shell:* "Overview (temporary)" shows the engine working until the Finances tab (M7). Finances, Retirement, Investments and Home are placeholders that can be switched on or off. Review, Transactions, Accounts, Profile and Settings are always shown.
  - *UI preferences* (theme, visible tabs, start mode) are stored in Qt's settings file (`~/.config/pyggy/pyggy.conf` on Linux). They contain no financial data. The profile, paychecks and rules live in the encrypted database.
  - *Keyboard:* sidebar arrow keys, Ctrl+1…9 to jump to a tab, F5/Ctrl+R to refresh, Ctrl+Shift+H to hide amounts, and keyboard accelerators on every form field.
  - *Switching from the keychain to an optional passphrase* (decision 11) is not built yet. The passphrase path is used automatically when no keychain exists.
  - *Rules from the review queue* match "description contains" (numbers stripped) plus the direction of money (in or out). The match text can be edited before saving.
- **Small decisions made during M2–M4** (made by Claude, routine; the user can override any of them):
  - *Savings-rate inputs:* "payroll contributions" in decision 13 counts pre-tax **and Roth** 401(k), payroll HSA, and the employer match, in both the numerator and the denominator. None of it reaches checking.
  - *Loan and mortgage payments* count as spending in full by default, because the principal/interest split isn't in the transaction data. There is an option to turn this off.
  - *Unmatched credit-card payment* (card not linked): goes to the review queue with the hint "tag as spending if this card isn't linked".
  - *Partner rent share* is never subtracted beyond that month's rent.
  - *Transfer matching:* equal and opposite amounts on two of the user's accounts within 5 days, closest date wins.
  - *Net-worth spreadsheet dates:* a month alone ("Jan 2024") means the end of that month, and a year alone means Dec 31.
  - *Demo mode* uses its own in-memory database, regenerated each launch, so it never touches real data.
  - *Accounts are archived, never deleted*, so history stays intact. Provider-removed transactions are hidden, not deleted.
- **Bare-bones UI for now.** The user is designing the UI separately in Claude Design and wants to drop it in later. Consequences: plain Qt widgets with no custom styling; all styling lives in one replaceable place (`pyggy/ui/theme.py`); every screen reads from plain view-model objects built from `finance_core` results, so a new design swaps widgets without touching data or maths. Decisions 7–10 (sidebar, Fusion palette, tiles, privacy toggle) stay as functional requirements but get no visual polish until the design arrives.
- **Linux first.** Package and test only the Linux AppImage for now. Windows (Inno Setup) and macOS (.dmg) packaging and the release workflow are deferred until a GitHub remote exists or those machines are available. *Why:* the user wants to see it running locally right away. This replaces the earlier "all three OSes before features" step.
- **AppImage self-test:** the build fails unless the frozen app passes `--self-test` (Qt loads, SQLCipher encrypts and rejects a wrong key, the keychain round-trips a secret). *Why:* these native pieces are the most likely to break when packaged.

## 2026-12-21 (round 2: interview answers)

The user accepted recommendations 1–20 with the changes below, and added 21–30.

1. **Sync:** on launch, every 6 h while running, and on manual Refresh. No webhooks. **Plus:** optional *start at login* and *keep syncing from the system tray* when the window is closed. Both are off by default. Login start uses the Windows Run registry key, a macOS LaunchAgent, or a Linux XDG autostart file. Linux GNOME needs the AppIndicator extension for a tray icon, and the app detects whether one is available.
2. **Free-only Plaid calls:** `/transactions/sync`, `/investments/holdings/get`, `/investments/transactions/get`, `/liabilities/get`, `/accounts/get`. Never `/accounts/balance/get` or `/…/refresh`.
3. **Item budget guard:** "logins used N/10" counter, confirmation before linking, update mode for re-auth, warning before any removal.
4. **Manual accounts in MVP.** **Plus:** importing the historical net-worth spreadsheet (date, actual, projected), from CSV or .xlsx via openpyxl, is in the MVP for plan vs. actual. General CSV/OFX transaction import comes right after the MVP.
5. **Plaid Sandbox and Production switch.**
6. **Secrets in the OS keychain**, with a passphrase fallback on Linux.
7. **Left sidebar navigation.**
8. **Fusion style, custom palette,** follows OS light/dark, with a manual override.
9. **Tab layout:** KPI tiles (with as-of) on top, charts in the middle, tables below. Estimates marked "est." with an assumptions tooltip.
10. **Privacy toggle:** Ctrl+Shift+H hides all amounts.
11. **Unlock:** automatic via the keychain by default, optional app passphrase.
12. **US only:** USD, US formats and US reference data.
13. **Savings rate** = (take-home − real spending + pre-tax contributions incl. match) ÷ (take-home + pre-tax contributions).
14. **Projections:** 5–9% nominal band (7% midpoint). **Changed:** **2.5% inflation**. The real return is shown next to the nominal one, e.g. "7.0% nominal ≈ 4.4% real", using (1+n)/(1+i)−1.
15. **"Enough"** = 25× the stated retirement spending, falling back to trailing-12-month real spending.
16. **Home defaults:** insurance 0.35%/yr, PMI 0.5%/yr below 20% down (drops at 78% LTV), maintenance 1%/yr, closing costs 3%, emergency fund of 6 months of real spending, federal LTCG plus a user-entered state rate, affordability against both household and own income.
17. **Property tax: changed.** For **New Jersey**, the bundled source is the NJ Division of Taxation's town-level *effective* tax rates (annual "General and Effective Tax Rates by County and Municipality" PDF, nj.gov/treasury/taxation/lpt/statdata.shtml), converted to versioned JSON by the update script. **Elsewhere**, county-level effective rates from Census ACS. The user can override any town.
18. **Listings:** CSV or manual only in the MVP. Ask before choosing any listings API. Never scrape.
19. **FRED key** requested in the setup wizard, with a manual-rate fallback.
20. **M0, then M1.** CI is written but can't run without a remote, so Linux packaging is verified locally first.
21. **Transaction history:** Link always requests `transactions.days_requested = 730`, the maximum. Plaid's docs confirm the value **cannot be changed once Transactions is added to an Item**, so getting it wrong would cost a login slot. History keeps growing while the Item stays connected. Investment transactions provide up to 24 months with no equivalent setting. For teams created after 2026-11-18, investment history loads asynchronously: right after Link only 30 days are available, and the rest arrives later. Since we have no webhooks, the app polls and treats `PRODUCT_NOT_READY` as "still loading". Investments and Liabilities go in `required_if_supported_products`, so linking a bank that lacks them neither fails nor bills them on paid plans.
22. **Prices:** **Tiingo** end-of-day prices (free account, user's own key; about 50 requests/hour and 1,000/day, covering stocks, ETFs and mutual funds; free for personal use). Daily closes are cached to build price history. Plaid's `institution_price` is the fallback, e.g. for 401(k) collective trust funds that have no ticker. Every holding shows its **price as-of** separately from the **balance as-of**. *Why:* Alpha Vantage's free tier (25/day) is too small, and Yahoo has no official API.
23. **Review queue:** tag a transfer or payment as friend repayment, partner's rent share, rent by check, investment, or internal transfer. Each answer can be saved as a rule (merchant / amount range / counterparty). Category edits are allowed. Rules are stored and editable, and manual tags always win over rules.
24. **401(k) and payroll:** the user enters the per-paycheck employee contribution (pre-tax / Roth), the employer match formula and the pay frequency. These feed the savings rate and cash flow, because checking never shows them. If a linked 401(k) account reports contributions, the app reconciles the two and flags any gap.
25. **No double counting** (rules in `finance_core.ledger`, each with tests):
   - Pending transactions are excluded from spending and from settled balances. When a pending transaction posts, its replacement is linked through Plaid's `pending_transaction_id`.
   - Credit-card payments are matched to the bank-side debit, and both are internal.
   - Trades: the cash leg and the share leg of an investment trade are one event. Unsettled cash is counted once.
   - Transfers between own accounts are internal. Contributions to investment accounts count as "invested", not spending.
26. **Partner:** optional second income, a cost-split %, and a marriage date. The filing status for a tax year is the status on Dec 31 of that year (married filing jointly by default once married, editable).
27. **RSUs:** excluded from net worth by default. Toggle to include them, plus a what-if view.
28. **Home bidding:** a per-town "typical % over asking". The calculator uses the likely sale price, list × (1 + %).
29. **Backup:** encrypted export and restore with a passphrase (SQLCipher export re-keyed from a passphrase via the KDF). It **includes the Plaid access tokens**, so a new computer works without re-linking and no login slots are used. API keys are included only if the user ticks a box.
30. **After the MVP:** This month, Where it went, Goals, Suggestions, and peer comparisons (SCF / Vanguard). The Retirement tab in the MVP therefore leaves peers out.

## 2026-12-21

- **Plaid usage model: free Trial plan, used carefully.** Plaid's Trial plan (US/Canada teams created on or after 2026-04-15) is free with real production data. It allows 10 Production Items (one Item = one bank login) and includes Transactions, Investments, Balance and Liabilities. Removing an Item does *not* free a slot. Every Item a user links counts toward their 10. Source: plaid.com/docs/account/billing (read 2026-12-21). *Why:* the user wants fully automatic data with no extra charges, and the Trial plan is the only free way to get it.
- **MVP scope updated:** Plaid linking with automatic sync, demo data, and the Finances, Retirement, Investments and Home tabs. The Home tab follows the user's detailed spec (sliders, FRED defaults, town comparison, listings, bidding adjustment). *Why:* user's instruction.
- **Working style:** interview first, recommend an answer for every open decision, check in on each tab's layout before building it, and log every decision here. *Why:* user's instruction.
- **Code signing: no paid certificates.** macOS builds are ad-hoc signed for free. Windows builds are unsigned. The README explains the one-time "Open Anyway" / "Run anyway" step. *Why:* the user doesn't want an Apple Developer ID. A paid certificate only removes a first-launch warning; it isn't needed for the app to run.
- **Repository: local only for now** (git, no remote). GitHub Actions workflows are written but can't run until a remote exists. *Why:* user's choice.
- **Stack approved:** Python 3.12+ / uv, PySide6 Qt Widgets, SQLCipher via `sqlcipher3-wheels`, a hand-rolled numbered-SQL migrator, `keyring`, pyqtgraph, `ofxtools`, `QPdfWriter` for PDF, pytest + hypothesis, ruff, mypy (strict for `finance_core`), `import-linter`, pre-commit + gitleaks, PyInstaller one-folder plus Inno Setup / dmg / AppImage. *Why:* proposed and accepted.
- **Minimal profile form and OFX/QFX import in scope.** *Why:* accepted. The Retirement tab needs age, income and a spending goal.

## Round 6: remaining designed screens (built straight through)

- **When to quit** follows the canvas note word for word, including "Fuck it." with a
  remembered "Say it politely" switch. Its date is the same sum as Retirement, so the years
  always agree. No country data ships: the canvas says the stay rules and Numbeo figures must
  be checked before shipping. You add countries yourself, with your own figures, and a country
  is never shown as "Now" when its age rule isn't met or it needs a pension.
- **First run** has 5 steps and 7 questions. It opens once, on real data, when the interview
  hasn't been done. "Redo the interview" in Settings opens the questions again. Answers go
  into the profile (birth year, take-home, housing, emergency months, retirement spending)
  and add any goals that are missing; skipped questions change nothing. Paychecks still live
  on the detailed page, now called **Household** instead of Profile.
- **Assumptions** in Settings (growth, inflation, "enough" multiple, large-purchase share,
  tax rates) are saved and used by every tab marked "est.". The defaults stay as decided
  earlier (7% growth, 2.5% inflation, 25 times spending, 5% of take-home).
- **Plaid keys are tested before they are saved.** If the test fails, the old keys stay.
  Saved keys show only their last four characters.
- **Savings rate (judgement call, user deferred it to me):** use the design's definition,
  (invested + 401(k)) ÷ (take-home + 401(k)), and call it what the sentence calls it:
  "You're investing {rate} of your pay". It counts only money that grows towards "enough",
  which is what the retirement date depends on. Cash that piles up in checking isn't counted
  until it's moved into an investment. This replaces decision 13's broader formula for the
  Retirement tab; the "To confirm" item is closed.
- **When to quit countries (user: "top 15 places people want to retire"):** International
  Living's 2027 Global Retirement Index top 10 (Portugal, Greece, Panama, Costa Rica, Italy,
  Mexico, France, Spain, Thailand, Malaysia). IL doesn't publish ranks 11–15 openly, so the
  next five are the Philippines, Ecuador, Colombia, the Dominican Republic and Vietnam, chosen
  from IL's own cost-of-living and visa category leaders.
  - Cost of living comes from World Bank price levels (household consumption PPP ÷ exchange
    rate, 2025, CC BY 4.0) instead of Numbeo, as the canvas allows. This avoids Numbeo's
    licence terms.
  - Each country uses its non-pension route where one exists. Panama and Italy are marked
    "Needs a pension". Italy is marked that way because its consulates usually refuse savings.
    Vietnam has no retiree visa.
  - Rules are dated 2026-12 and say "check again" after 6 months. They come from published
    summaries and have not been checked with consulates; the canvas says to check before
    shipping, so that is still open.
  - "Extra a year if you move" defaults to $6,000 and the user can change it.

## Round 7: before the public release

- **Keys only in the OS's own protected store (user instruction).** pyggy accepts only Secret
  Service or KWallet on Linux, the login Keychain on macOS, and Credential Manager on Windows.
  It refuses plain-text and file backends; without one of those stores, keys live in memory for
  the session. Windows credentials use *local machine* persistence, so they never roam.
- **Nothing secret goes into backups (user choice; replaces part of decision 29).** API keys
  and Plaid access tokens stay in the OS keychain of the computer that made them, and the
  "include API keys" option is removed. After a restore on a new computer, each bank shows
  "Link again on this computer". Linking again uses one of Plaid's 10 lifetime Trial logins;
  the user accepted that cost.
- **Logs and error messages are redacted.** The FRED key was reaching `pyggy.log` through
  httpx's INFO request logging, which is now fixed. The data folder and files are owner-only on
  Linux and macOS.
- The repository goes **public** on GitHub with a SECURITY.md that points to private
  vulnerability reporting.
- **Mascot: Monty** (user's pick from the canvas "Mascot ideas"; Pip was the first choice,
  then switched). His head is the app icon and the sidebar logo, as the canvas suggests for
  small sizes. The full coiled Monty appears on the First run welcome, the "Nothing here yet"
  screens and Settings → About. The SVGs are copied from the canvas into
  `src/pyggy/ui/design/mascot/`.
- **Start screen on every launch.** It shows Monty, the name, the version and today's date.
  - The first time, it offers your own data or the sample household.
  - Once you're set up, it greets you by time of day and first names while your numbers load.
    It stays at least 1.6 s and at most 10 s.
  - Names are read from the encrypted database after it unlocks; they are never copied into
    the plain settings file.
  - Starting in the tray at login skips the screen.

## Round 8: design refresh (Today, Property, Buy a home, new look, motion, Monty)

- **New tokens file** (user-supplied) replaces the old one and is kept exactly as exported.
  `heroink` (#FFFFFF) and `sidebar_item_small` (32) are filled in by `tokens.py`.
- **Depth:** cards have 18 px corners, no border and one soft shadow, pre-rendered once into a
  nine-slice image and painted by the page behind each card (no live effects). This overrides
  the earlier "no shadows, solid colours" rule. Tiles use the token gradients (160°). Lines are
  monotone curves through the exact points, and the area under a line fades from 33% to 2%.
- **Motion:** the token timings apply, with ease-out everywhere. Reduce motion in Settings, the
  OS's own setting (GNOME, KDE, Windows, macOS) or `PYGGY_REDUCE_MOTION=1` sets every duration
  to 0 and stops idle animation. "Replay opening" lives in Settings.
- **Monty** is one QPainter widget ported from the canvas code (idle, coin drop, joy, nap,
  2 to 4 coils). He appears only in the sidebar mark, Today, first run, the start screen
  (user OK'd), empty screens and finished goals; he was removed from Settings → About. The app
  icon is his head on a blue tile, as in the canvas.
- **Charts stay hand-drawn with Qt (no pyqtgraph).** They do what the design's Qt guide asks:
  snapping hover, bands, a linked timeline, rounded bars, stripes and masks. The user agreed.
- **Mortgage and "enough" (user):** the mortgage payment is part of spending until payoff. If
  the loan is paid off by the year "enough" would be reached, principal and interest drop out
  of retirement spending; property tax and insurance stay in. Net rental income reduces the
  yearly spending that "enough" must cover. The home you live in is never counted as part of
  "enough".
- **Markets card** uses the user's FRED key (S&P 500, Nasdaq, 10-year, 30-year mortgage).
  Without a key, the card says how to connect FRED.
- **First run** has 8 questions (the design's list, with "Do you own any property?").
- **Today (step 4):**
  - Prices come with the dividend per share (Tiingo divCash), stored in a new `dividends`
    table. A fund that fell while paying a dividend at least half the size of the drop is
    described that way.
  - FRED's S&P 500, Nasdaq and 10-year Treasury are fetched at most once a day with the user's
    key.
  - Market hours come from a NYSE rules calendar (holidays, weekend observance, 1 pm closes).
  - "Since you last opened" is a timestamp stored in the encrypted database when Pyggy closes.
  - The demo gets fictional daily closes and one fictional dividend, labelled demo.
- **Property (step 5):**
  - Properties live in the encrypted database. Adding one for real data creates by-hand value
    and mortgage accounts, so net worth moves by the difference.
  - RentCast value checks are at most monthly per property, and the person's own figure always
    wins.
  - Value is flat after today.
  - The "enough" rules: rent after costs reduces the spending "enough" covers, and a home
    mortgage paid off by the "enough" year drops out. That mortgage rule applies only when
    retirement spending comes from actual spending, not a typed-in figure, so it isn't counted
    twice.
  - The demo shows a made-up example owner household (invented addresses and numbers, not the
    mockup's) and never adds it to net worth.

## Round 9: start screen, questions as data, children and 529

- **The database file is encrypted (checked).** SQLCipher AES-256 covers the file and its
  write-ahead log: no SQLite header and no readable text on disk. The app keeps saying
  "encrypted". CSV and PDF exports are not encrypted, and the app warns before writing them.
- **Start screen fills the window.**
  - First time (setup not finished or skipped): Set up my own, sample data, or restore a backup.
  - Coming back: shown only when a password is set, with Monty napping until it's unlocked.
    With no password, Pyggy opens straight to Today.
  - "Welcome back" can't show names before unlocking, because they're encrypted. "Last opened"
    is a date kept in the settings file.
  - The sample household is marked on every tab, with a "Set up my own" button that restarts
    Pyggy with your own data.
- **Lock with a password (user OK'd).**
  - Turning it on re-encrypts the database with an scrypt key from the password and removes
    the keychain key. Turning it off re-encrypts with a new random keychain key.
  - Losing the password means restoring a backup; Pyggy says so when it's set.
  - The old "On start" setting is gone.
- **The 529 state table** says "may give a tax break" by default. A state is called "no break"
  only after checking its official tax site, and each row shows its date (user OK'd).
- **College in Retirement** is counted once the person enters an amount or a monthly figure;
  until then a note says it isn't included. Childcare counts straight away (user OK'd).
- **Questions are data** (`viewmodels/questions.py`): id, page, type, default, follow-ups,
  and what each answer changes.
  - Short is 9 questions and Full is 19, over up to six pages. Follow-ups don't count toward
    those numbers.
  - Fields start blank except talk, which starts at Politely.
  - Setup runs inside the app window: link accounts, check them, questions, finished, Today.
    Answers are saved after each page, and "Redo the interview" reopens the pages filled in.
  - With no linked accounts, pay and spending start empty and nothing says they were worked
    out from accounts.
  - Children are stored as ages with a date, never names. Childcare's end date defaults to
    September of the year the youngest turns 5. College adds one goal per child from the year
    they turn 18, with no cost built in.
  - Towns are stored with their state, in one list shared with Settings and By town. Pyggy asks
    which state when a name matches more than one; pasted lists and duplicates are handled.
  - "No, I rent" and "The home I live in" exclude each other.
  - The old first-run wizard is gone.
- **Children in the money maths:**
  - A college goal with an amount is a one-off draw on investments in September of the year the
    child turns 18, less what the 529 is expected to hold by then (balance plus monthly, no
    growth assumed).
  - Childcare drops out of retirement spending once it ends, but only when that spending comes
    from actual spending (a typed-in figure is left alone). Its end date can be changed in
    Settings → Household.
  - Retirement and When to quit both include all of this, and Retirement notes what's counted
    and what isn't yet.
  - A 529 counts toward the college goals, spread evenly. A linked 529 (Plaid "529" or
    "education savings account") replaces the typed balance and is kept out of retirement
    money.
  - A Kids category appears only for households with children. Without children, college goals
    and anything about children stay hidden.
- **Goals may have no amount yet.** Such a goal is never "done", has no finish date, and is
  never counted as behind. This fixed a crash on blank amounts from setup.
- **RentCast:** each watched town is re-checked weekly, or less often when weekly checks would
  pass the 40-per-31-days cap: days between checks = max(7, ceil(31 × towns ÷ cap)).
- **Towns to watch** in Settings is the same list as the question and By town. Saving it keeps
  each town's other details, such as commute time.
- **For your children (Suggestions)** has no yearly worth and no dollar figure, and never
  names a plan or fund.
  - No 529 yet: look into one. 529 in cash: choose an investment. Not sure whether there's a
    529, or how it's invested: find out.
  - A 6 month cushion is suggested without changing the person's answer.
  - None of this appears without children.
- **The state 529 table** (`reference_data/education/state_529.json`) lists the design's 13
  "no break" states but marks them unverified, so the app says "may give a tax break" for
  every state. A row only says "doesn't give" once its official state source and date are
  filled in. That checking is still to do before any release.
- **When to quit, re-checked against its updated board:**
  - "Say it politely" is a header toggle, on by default.
  - A "why" line explains the sum.
  - The countries have an All / Quit now filter, and selecting one shows its detail (when,
    cost, enough, what you have, what it takes to stay).
  - "Your numbers" (yearly spending, investing a month, extra a year) share spending and
    investing with Retirement's sliders.
  - The countries list follows the "another country" answer.
- **Polish pass:**
  - Money waiting to be sorted is never called a category's spending. "Uncategorized" is left
    out of "largest category", and This month shows it as "to sort" rather than over budget.
  - "After rent" is only said when rent has been paid this month.
  - Where it went's 12-month bars have month labels and a hover.
  - The "Sort transactions" suggestion is tagged "Tidy up", not "Trade-off".
  - Layout fixes: the Goals axis no longer clips, spin-box arrows are hidden, dates read like
    "Jan 15, 2025", and Settings buttons and Household fields are no longer stretched.
  - The Investments cushion column uses the table font.
  - The stale "restart Pyggy" note on Connections is gone, and singular/plural wording is
    fixed.

## Round 10: history and storage

- **Migration 4 is additive only.** Before an existing database is migrated, the encrypted
  file is copied. If anything fails, or any table ends with fewer rows, the copy is put
  back. The copy is deleted after the next launch that needs no migration.
- **History kept:**
  - Each Plaid investment transaction's subtype (contribution, match, dividend, reinvested
    dividend, fee). Connections that lack it re-pull 24 months once.
  - Daily property values and loan balances.
  - Budgets, goals, profile, properties and Buy a home settings as they were (one row per
    change), and each questionnaire answer with the date it changed.
  - Older months use the oldest saved value until history exists.
- **Net worth over time** (`finance_core.history`):
  - Sources are saved > imported > estimated. A day with no record stays a gap.
  - Bank and card balances are worked back from transactions only when every account
    recorded from the start can be worked back. Otherwise there are no points, because a
    partial total would look like a drop.
  - An account seen for the first time is marked as added, not counted as a gain.
  - An account with no data is left out and labelled, never counted as zero.
- **Older balances** can be typed per account. A day Pyggy already saved is never replaced.
  Accounts shows "Goes back to" for each account.
- **Backups:**
  - Back up now runs straight away and shows the time.
  - Weekly backups are optional. Both use a passphrase kept in the system password store and
    save to a folder the person picks; the newest 8 are kept.
  - The "can't be recovered" warning is shown when the passphrase is chosen and on the
    Settings card.
- **Exports:** CSV and PDF both warn before saving.
- **Delete all data** removes the database, its working files and safety copies, the salt,
  and every key and token. It says backups and exports saved elsewhere are not deleted.
- **One profile** (`finance_core.profile`, built once per snapshot in
  `viewmodels/money_profile.py`, 24 months) feeds every tab:
  - Where it went: its months and "usual".
  - This month and Finances: budgets, "after" categories, and invested without the 401(k).
  - Retirement: investing a month, yearly invested totals and the savings rate.
  - Tests check that categories add up to each month's total, that Invested by month
    equals Retirement's years, and that saved + market + added = the total change.
- **Paybacks** lower the category of the purchase they match: the person's pick, or the one
  purchase with the same amount (or twice it) in the 60 days before. Otherwise they sit on a
  "Paid back, purchase not picked" line until picked.
- **A partner's rent share** lowers Rent. Every tab uses the "after" figures.
- **Invested by month:** a brokerage buy is paid from a sale first (moving between funds),
  then a dividend (reinvested: growth, not new money), then new money. Cash moved into a
  brokerage that hasn't bought anything is "waiting". The 401(k) and match come from the
  paycheck settings, or from the account's own records when those aren't set, never both.
- **Saved vs market:** market = the change in investments and property values less money
  moved into investment accounts (transfers, 401(k), match). Saved = everything else.
  Added accounts count as neither. Imported totals without bands only extend the chart.
- **Your profile** opens from Settings and the names in the sidebar:
  - Typed "normal month" figures win on every tab.
  - "Not right" switches a line off.
  - It lists answers with their last-changed dates, and days left blank.
  - Under 3 full months it says "Not sure yet" and shows no range.
- **New screens:**
  - **Net worth, all years** (from Finances' "All years"): saved vs market tiles, average
    month, a month-by-month chart with source styles and added-account marks, "Why it moved"
    by year, and where the history comes from.
  - **Net worth import:** match columns, preview, counts added and skipped, never touches a
    saved day, can be removed later. Sparse imported rows are joined by the dashed line only
    for drawing.
  - **Money invested** (from Investments): by month, by account and what counts.
  - **Real spending** and **Recurring and owed**, described above.
- **Questions** are 9 short and 21 full. Full adds pay before tax and filing status. A
  partner adds their own page (take-home and pay before tax, how costs are split: +2). After
  "Yes", children get their own page (ages, childcare, college with follow-ups for the
  yearly amount and the 529: +3).
  - The 401(k) question asks the amount each paycheck and the match.
  - The partner's pay is saved on the partner and never added to the person's income.
  - "We pool everything" makes money between them a transfer and stops Real spending asking.
- **College** comes out of investments in the years each child is 18 to 21, at the yearly
  amount set. The 529 pays first (balance plus monthly until then, no growth).
- **"Invest what childcare frees up"** and **"Partner invests a month"** (starts at 0, never
  guessed) are one saved pair. Retirement, When to quit, Today, Goals and the PDF all use
  them, so the years agree.
- **RSU tax rate** on the What if starts from the federal bracket for the filing status and
  pay before tax (the dated IRS table), plus Medicare. State tax isn't included and the
  tooltip says so; the slider overrides it.
- **Sidebar** groups follow the canvas: Today and Finances unlabelled, then Spending, Future,
  What you own and Setup. Labels are plain, groups don't fold, and the list scrolls when the
  window is short. Household stays under Setup.
- **One copy of holdings:**
  - Investment accounts with a balance but no listed holdings (e.g. a typed-in 401(k)) show
    as one "Account balance" row.
  - Retirement's invested money is the sum of the same rows Investments and Today show
    (529s are left out of Retirement).
  - The dividend card leaves out 401(k)-style plans.
- **Shared chart style:** solid lines 2px or wider get a soft fade beneath. Bar strips grow
  once when a tab opens (off with Reduce motion), and every bar has a hover showing its
  figure. Labels under bars show only when there are 14 or fewer.
- **Monty's new python skin** comes from the canvas images, cropped to one shared box so the
  poses line up: idle, coin, happy, asleep, plus the tongue now and then. A slow bob stops
  with Reduce motion. Under 72 px only the head shows, with no scales or ribs. The app,
  window, Windows .ico, Linux .png and macOS .icns icons are the new ones (the .icns is built
  from the 128 and 256 px PNGs).

## Two people (after 0.3.0)

- **Person 1 and person 2** in code and the database (migration 5 converts old "self" and
  "partner" owners). Names come from the profile, so they're never asked twice. The interface
  uses names, or "partner", "another person" and "they", never husband, wife, he or she.
- **Plaid keys:**
  - Each person has their own keys in the system password store. Person 1 keeps the original
    key names; person 2's end in ":2".
  - Every bank sign-in records whose keys made it and always syncs with them. Each person has
    their own 10 free links and Plaid user id.
  - If one person's Plaid account fails, the other keeps syncing.
- **Joint accounts:**
  - Matched on bank, ending, type and balance, and always asked about. Until answered, one
    copy counts and the other is "waiting".
  - After Yes, both links stay and one copy counts; if the counting link breaks, the other
    takes over. After No, they're two accounts.
- **Views:**
  - Together, or one person: their accounts plus their share of joint ones (half unless set
    in Settings).
  - Transactions are classified Together first, then split, so card payments and transfers
    stay transfers. The two views add up to Together (tested).
  - The switch shows only when a second person has accounts. It sits beside the title on
    money tabs, remembers its choice, and setup tabs always show Together.
- **Owner marks:** an initial in a circle, or both circles plus "joint", never colour alone.
  They appear on accounts, purchases and holdings.
- **Setup:**
  - After the first keys, "Add another person" (name, client ID, secret; the privacy line
    first; keys tested before saving).
  - The check step shows and changes owners and asks about joint accounts first.
  - Two sets of keys fill in "Me and a partner" and drop "Just me". "Something else" drops
    joint filing.
  - The partner page gets a 401(k) question when both are linked (11 short, 24 full, +3 with
    children). With one set of keys, the partner page offers to add the other person's
    accounts.
  - Each person's take-home is filled in from their own accounts, or left blank.
  - Setup finishes on Together.
- **Added later:** adding a second person from Connections runs only keys, link, check,
  joint accounts and the partner page.
- **Removing person 2** deletes their keys and sign-ins, and keeps or deletes their history,
  as asked. Deleting lifts the append-only guard for that one request only.

## Two people, finished (0.4.0)

- **Moving a purchase:** a purchase from a joint account can be moved to one person (Where it
  went, "Whose is it…"). It then counts wholly for them and not at all for the other; Together
  never changes. It's stored as transaction id -> person in the `moved_purchases` setting, and
  the person views still add up to Together (tested).
- **Goals:** a goal belongs to one person or both (stored as `whose`: "1", "2" or absent). One
  person's view shows their goals and the shared ones. Retirement and When to quit stay
  Together.
- **Goals edits change the stored goal by id.** Before this, editing any goal rewrote every
  goal from what was shown: the 529's share went into storage (counted twice next time) and
  college goals lost their marker. Saved and Each month now move the stored figure by the
  amount typed minus the amount shown.
- **Marks on bills:** the Recurring table and Finances' account list show whose each bill or
  account is.
- **Summary sentences** follow the canvas template word for word: "Together you're worth…
  Joint accounts are counted once." / "{Name} is worth…, counting {share} of the joint
  accounts…". "After rent, {category} is the largest category" is left out when no other
  category has spending.
- **RSU state tax:** none in a state with no tax on pay (`tax/state_wage_tax.json`, each row
  checked against the state's own site; Washington's row ends on 2027-12-31 because its new
  tax starts in 2028). Anywhere else the person enters their rate in Settings, RSU grant.
  Pyggy never estimates a state rate.
- **State 529 rows:** checked on 2026-12-22 against each state's own site. The nine states
  with no tax on pay and North Carolina (deduction ended in 2014) are marked verified.
  California, Hawaii and Kentucky have 2025–2026 bills that would add a deduction, and
  whether they passed wasn't confirmed, so they stay unverified and Pyggy says "may".

## Assistant: local models only (canvas "Assistant")

- **Local models only.** The cloud providers (Claude, ChatGPT, Gemini, OpenRouter) were
  removed, along with the `anthropic` dependency, the cloud keys, the send sheet, the redactor
  and the sent log. The user's reason: cloud models defeat the purpose of a local-first app.
  - Where it runs: Built in (llama.cpp, a one-time download), Ollama or LM Studio.
  - A model address that isn't this computer (127.0.0.1, localhost, ::1) is refused. A test
    records every connection during a question and checks they're all 127.0.0.1.
  - Migration 6 (the sent log) was dropped before any release shipped it.
- **Pyggy computes every figure.** The model gets a fixed set of read-only lookups, one
  what-if tool, and `propose_budget`. That last one only describes a change; the window shows
  "Change it" and "Not now". There's no free database access and nothing that writes or trades.
- **What-if engine** (`finance_core/whatif.py`; the card in `viewmodels/whatif.py`):
  - The six inputs: market move, share sold, what to buy, more a month, years, and selling
    before or after the move.
  - A market move changes stocks only. A fund is a bond if its type is fixed income or its
    name says bond, treasury, stable value or money market; cash is cash.
  - Tax is due only on a gain in a taxable account (long-term rate stacked on pay when known,
    otherwise a flat 15%, est.). IRAs owe nothing now, a loss owes nothing, and a fund inside
    a 401(k) is left out of the sale, with the reason shown.
  - Whatever is bought grows at the default rate: Pyggy never guesses one company's growth.
    The card always works out "if it fell by half", including that When to quit date.
  - The rows are worked out with `RetirementData.outlook` and the plan Retirement and When to
    quit show (sliders and ticks). With nothing changed, every figure is today's and the dates
    are the tabs' dates (tested, with and without the ticks).
  - Compare: keep against switch, after the same market move. The new holding's growth comes
    from a slider; the card shows how far ahead or behind the switch ends up, and the growth
    at which the two come out level.
- **Model's view:** local models may predict and recommend, in a separate labelled block.
- **Answers** (`assistant/answers.py`): every number in the model's sentences must be one Pyggy
  supplied, or one the person typed. Rounding as written is allowed ("$355,600" or "$356k" for
  355,646.12); any other number drops the sentence. The view after "My view:" is kept apart
  and isn't checked, since a limit the model suggests, such as 5%, may appear only there. Each
  kept sentence links to the tabs its figures came from.
- **Chats** live in the encrypted database (migration 6: `chats`, `chat_messages`). Each answer
  keeps the figures and date it had, who it was about and which model wrote it.
  - Delete takes effect at once and can be undone; deleted chats are purged at the next launch.
  - "For 30 days" purges older chats at launch; "Until I quit Pyggy" deletes them on quit.
- **The tab:**
  - It shows only when the assistant is on.
  - Conversation column at most 800 wide. "What it's using" sits beside it and becomes a
    button below 1250 wide.
  - While it works: Monty thinking, steps as they really finish, time so far, and the usual
    time measured on this computer (kept in the window's prefs). Stop and "Show just the
    figures" both work.
  - On a problem the question stays in the box, with "Nothing left this computer."
  - The scenario card recomputes live from its six inputs. Old answers show the figures they
    had, with "Ask again with today's figures".
  - "Open in Retirement" overlays the what-if on Retirement ("Nothing is saved", "Back to your
    plan").
  - A proposed budget changes only after "Change it".
- **Settings, Assistant:** on/off, where it runs (Ollama and LM Studio found, "Use this one"),
  single purchases on or off, how long to keep chats, delete all chats, and what it can't do.
  The main Settings has one switch and a link.
- **Built-in model:** Qwen 3, 4 billion, Q8 (4.28 GB, Apache 2.0), pinned to commit bc640142
  with its SHA-256. It's run by llama.cpp (`llama-cpp-python`, the optional `builtin` extra).
  - That package is published only as source, so it's compiled in the release builds. Ordinary
    development doesn't need a compiler: `uv sync --extra builtin` to try it.
  - The download resumes with HTTP range requests on a `.part` file, so it survives quitting,
    and the file is checked before use. It's the only network use the assistant makes, and it
    sends nothing about the person.
  - The model is loaded with its own chat template (`chat_format="chat_template.default"`).
    llama-cpp-python otherwise guesses "chatml", which drops the lookups. Qwen's
    `<tool_call>` output is read back into lookups.
  - Tested on a real Qwen3-4B (Q4) on this laptop's CPU: it asked for the what-if with the
    right inputs and answered with Pyggy's figures, in about 43 seconds for two rounds.
  - The self-test checks llama.cpp loads in the frozen app; the PyInstaller spec copies its
    shared libraries to `llama_cpp/lib`.
- **Ask about this:**
  - The button sits beside Hide amounts on tabs with money on them, only when the assistant
    is on.
  - From 1250 wide the panel docks at 384 and the tab narrows beside it; below that it opens
    over the tab as a solid card.
  - It asks one starting question about what stands out on that tab, such as a negative Left
    to spend or the first category over budget, and only when the panel opens.
  - It follows the tab you move to ("Looking at {tab}, {time}"). "Open full tab" carries the
    saved chat and its context to the Assistant tab.

## Plaid keys and bank links (canvas "Paste your Plaid keys", "Link accounts")

- **No keys saved:** the first-run link step shows three steps:
  1. "Open Plaid's site" opens dashboard.plaid.com/signup in the default browser.
  2. Client ID and Production secret, both masked. "Test and save" checks them with Production
     first. If only Sandbox accepts the secret, it says it's the Sandbox secret; if neither
     does, it says the secret may be the Sandbox one. Saved keys switch Pyggy to Production.
  3. Banks are linked here, one at a time.

  The bank list stays hidden until keys are saved.
- **One pair of keys per person, two at most.** Each bank sign-in keeps the person whose keys
  made it (`connections.person`). Starting, checking and finishing a link all use that
  person's keys.
- **Linking:**
  - Hosted Link opens in the default browser, never an embedded view.
  - The step shows "Waiting for you to finish in your browser" and polls /link/token/get
    every 3 seconds. "I've signed in" checks at once; Cancel stops waiting; the link expires
    after 30 minutes.
  - The Connections dialog has the same wording and button.
- **"Linked so far"** comes from Pyggy's own records, for each person, with banks needing a
  sign-in and joint accounts still waiting. "Link another" comes after it.
- **Before linking**, a person who already has banks is warned: linking one again uses another
  of their 10 links, and removing a bank doesn't give one back. A broken sign-in should use
  Reconnect (update mode) instead. This shows in first run and in Connections.
- **Add another person:** both names, their client ID and Production secret, the privacy line;
  their keys are checked with Production before saving.
- Keys and access tokens stay only in the OS password store; tests check nothing reaches the
  database. Tests use a fake Plaid server and made-up keys ("prod-…", "sbx-…").

## First real sync: everything worked out automatically

The first run on real accounts showed the app leaned on manual setup and on the sample
household's complete data. Fixes:
- **History keeps coming.** Plaid sends older transactions over minutes to hours after
  linking. Pyggy stores each bank's `transactions_update_status`. While any bank isn't at
  HISTORICAL_UPDATE_COMPLETE, a banner says so plainly and Pyggy syncs again every 5 minutes.
- **401(k) without a form.** When no paycheck settings are saved, they're worked out from
  the setup answer: amount per paycheck and match as a share of pay. How often you're paid
  comes from the gaps between paychecks in checking (every two weeks until two are seen).
  Contributions stop at the IRS limit. Every tab uses the same settings (`viewmodels/pay.py`).
- **IRA limit** counts deposits Plaid reports inside IRA accounts.
- **Paybacks count straight away.** Money in through Venmo, Zelle, Cash App or PayPal is a
  payback and lowers spending without asking, replacing round 10's "only after you choose".
  It can still be marked as something else.
- **Budgets only from complete months.** A month counts as "usual" only once every spending
  account has history for all of it. A category with no usual month isn't "over" a $0
  budget, and until a full month is in, the budget tiles and summaries say so.
- **Where your pay went** only uses months where pay has been seen.
- **Retirement, rebuilt for reading:**
  - a plain summary (invested, a month, when you'd reach "enough" and at what age);
  - tiles for invested, each month (share of pay before tax, split by account in the
    tooltip) and this year's limits;
  - "Where you're heading": invested by year with ages, the 5% to 9% band and the "enough"
    line;
  - "What you put in, year by year": by account (401(k), employer match, IRA, brokerage),
    with year-end balances.

  The monthly pace is this year's, annualised and capped at the IRS limits, so someone who
  maxes out their accounts is shown doing so. Retirement and When to quit start from it.
- **Today:** holdings show shares; This week predicts paydays and lists the next bills after
  this week.
- **Testing:** `tests/fixtures/sparse_household.py` is a made-up household shaped like a
  first real sync. Screens are checked on it as well as on the sample household.

## Investments, redesigned

- **Holdings:** the holdings and prices tables stay. Underneath, "How each recent buy is
  doing" lists every buy from about the last four months (date, account, fund, shares, price
  paid, price now, gain and %), reinvested dividends marked ↻, with a totals row. Beside it,
  "What if the market moves?" has one slider and shows everything invested, stock funds,
  401(k) funds, bonds and cash (which don't move), gain over cost, taxable gain and the price
  of the biggest fund. Side by side only when there's room; stacked at 1100 wide.
- **What if:** "Projection: money in vs. growth": today, in N years (with age) and the market
  growth share, a stacked area chart (what you have today / new money / market growth) and
  sliders for yearly investing (starts at this year's pace), growth and years. Before
  inflation, labelled est., with an honest footnote. The RSU section, when a grant is saved:
  scenario buttons (½× to 10× of today's price), price and tax sliders, three boxes and the
  vesting table with cumulative units and value.
- **Income and history:** dividend income (per year est., taxable part, received this year,
  one row per fund and account: shares × per share), the taxable-account tax view (unrealized
  gain, this year's dividends and sales, recent buys below cost) and "Tracking over time", one
  row per day Pyggy saved holdings.
- Dividends Plaid sends as type "cash", subtype "dividend" now count.
- Retirement keeps the shared views; only Investments uses the new ones.

## Where it went, rebuilt around the year

- **Views:** This year, Against last year, Real spending, This month. This month keeps the
  category table, every transaction, search and the review flow; its two cards stack when
  the window is narrow so the list keeps its columns.
- **This year:**
  - "Where your money went": one bar of categories with a legend and shares. It covers
    cards and cash accounts, after merchant refunds and **before** friends paid you back
    (a payback rarely says what it was for); the note gives the amount paid back. Clicking
    a category scrolls to its card.
  - Categories are gathered into broad groups (Groceries, Dining, Coffee and Alcohol are
    Food & drink; Rent, Utilities and Phone are Rent & utilities, and so on). A category
    Pyggy doesn't know stays its own group.
  - Fun facts come only from the person's own purchases and show only when the data holds
    them: most-visited place (6 or more visits, not bills or transit), orders at the top
    shop, rides and transit, biggest purchase, coffee runs, meals out, fitness,
    subscriptions. Six at most.
  - A card per group: total, share, purchases, a month's pace, January to December (the
    month in progress dimmer), one computed insight (the split inside the group, one place
    over half of it, the biggest single item, the months it came in, refunds), the top
    eight places with counts and "Everything else". Clicking a place opens its purchases.
  - Groups wear eight fixed colours, stepped for light and dark; later ones are grey.
- **Against last year:** the same days in both years, before repayments, as paired bars
  with the change on the right, and three totals: before repayments, after friends paid
  you back, and everyday spending (no travel, and no one-off purchase of $500 or more at
  a place paid only once). When history starts after January 1 of last year, the
  comparison starts a year after the first full month, so both stretches are complete;
  with less than that it says so.

## This month, redesigned (canvas "This month", "ThisMonthRecurring")

- **Budget view:**
  - Three tiles: "{Month} spending so far" (through today, and what's left of the budget),
    "On pace to finish {Month} at" with a thin bar against the budget, and "Lowest checking
    balance ahead" with the day it's reached. Until a full month of history is in, the tiles
    say the budget comes later and the bar is hidden.
  - "Cash-flow calendar · next 30 days": checking as a step line, a green dot for money in
    and a red one for money out, and the list of what's expected underneath.
  - "How the pace is worked out": spent so far, rent already paid, bills already paid, the
    everyday spending rate a day, bills still to come, everyday spending for the days left,
    and the projected total. Rent and bills count once, so rent early in the month doesn't
    inflate the daily rate. Spending is after money paid back, as everywhere else.
  - Spending through the month and By category stay underneath; the category "Pace, est."
    column went, since the projected total is now worked out this way.
- **The pace on this tab** is spent + bills still due this month + the everyday rate × days
  left (`finance_core/month_ahead.py`). It works from the first week of real data, where the
  older "typical rest of month from past months" needs months of history. The Finances tab
  still uses the older figure; the two should be brought together.
- **The forecast** (shared with Finances and Today):
  - paychecks come from how often you're paid once two are seen, when there aren't enough
    for a regular series ("Paycheck (est. date)");
  - a card paid from checking is expected a month after its last payment, for what's on the
    card now ("balance now, est.");
  - the lowest point counts today's balance, so it's never above what's in checking now.
- **Recurring and owed:**
  - "Recurring charges audit": each repeating charge with a plain type (Phone, Gym, Music,
    from Plaid's category, else Pyggy's), Active / Yearly / Stopped, last charge, next
    (est.), this year's total × times, and about how much a month. The badge totals active
    charges a month and a year. Two or more active charges of a type where one is usual
    (phone, internet, gym, music, streaming, insurance, utilities) get a note.
  - "Friend IOU tracker": who, for what and how much, typed in place, stored in the existing
    `owed` table; money in for the same amount is offered as "Is {date} them?".
  - "Paid back by friends": paybacks by month from the real-spending figures, from the first
    month with one (six months at least).
- **Colours:** money in and out use a green and a red tuned for each mode, kept in
  `ui/charts_month.py`; the palette has neither.

## Retirement, redesigned (Plan vs actual, outlook, peers, mix)

- **Tiles:** Invested for the future (the same holdings as Investments, with the kinds of
  account); this year's savings rate, of take-home pay plus 401(k), counting only months where
  pay was seen; ahead of or behind the plan when one was imported (net worth against the plan),
  otherwise when you'd reach "enough"; progress to "enough" with a thin bar.
- **Plan vs actual:** invested at each month's end up to today, a dot at today, then the
  projection at the plan's growth with the 5% to 9% band, five years ahead, in dollars of each
  year. The imported plan is dashed and labelled as net worth. A dashed line marks the next
  round amount above today. Under it, "Invested each month" stacks money from the bank, the
  401(k) and the match (both estimates from pay settings), with each year's total above its
  bars and "Projection assumes $X/yr invested".
- **Retirement outlook:** cautious 3%, middle 5% and strong 7% growth after inflation, so all
  figures are in today's dollars, with yearly income at a 4% withdrawal, a line chart by age
  and the 25x spending line, and when each reaches it.
- **Adjust the outlook:** invested today, yearly savings to brokerage and IRA, yearly 401(k)
  (up to this year's limit), years from now with the age, and spending. They start at this
  year's pace by kind; the match is added as it is. Untouched sliders use the exact figures.
  The growth slider is gone: the outlook shows three rates instead. When to quit's "investing a
  month" moves the brokerage and IRA savings.
- **Relative to peers:** net worth on a log-scale bar against your age group and the group a
  decade older, from the Survey of Consumer Finances, with the typical household and where the
  next round amount would put you. Nothing else is compared: Pyggy has no survey data for
  401(k) balances or savings rates.
- **By tax treatment / What it's invested in:** stacked bars from the same holdings. Holdings
  are sorted by fund name and type (US stocks, international, target-date, single stocks,
  bonds, cash); unplaced funds are "Other funds" and balance-only accounts "Not known".
- **Kept:** contribution limits (now bars) and "What you put in, year by year". Milestones
  went: the outlook chart and its sentence cover them.

## Second real-data pass (2026-12-23)

- **One invested figure.** Money in by month and kind (401(k), employer match, IRA, brokerage)
  is worked out once in the snapshot. Finances "This year", "By month", Retirement and the
  contribution limits all read it, so they agree. Each month uses the larger of what the
  accounts report and what left the bank for them.
- **IRA from bank transfers.** A bank doesn't say which account at a brokerage a transfer went
  to. A single transfer for exactly a year's IRA limit (or last year's, by April 15) counts as
  an IRA contribution when the household has an IRA. The rest of the bank money is brokerage.
  An IRA never takes more than its limit in a year.
- **Year by year** shows past years, this year and five years ahead, with the columns named
  by where the money comes from (pay or bank).
- **Tables show $** on every amount (the earlier no-dollar-sign table style is dropped).
- **Same fund, one row** on Investments: shares, value and cost add up across accounts; a
  "$ paid" for several accounts is split by shares.
- **Categories open their purchases** from Finances ("Where your pay went") and This month;
  Where it went shows which category it's filtered to, with a way back to all.
- **No usual month yet:** category bars compare categories with each other, with no marker.
- **Tabs with views** are as tall as the view showing (FitStack), so tiles never stretch.
- **Today's week** is a full-width strip of seven days with short money pills; a market note
  shows only on unusual days.
- **Search** waits for a short pause and redraws only the list; the tab's views are worked
  out once per sync.

## 401(k) past the limit: spread or stopped early, per year (2026-12-23)

- A setup answer per paycheck that would pass the yearly 401(k) limit used to stop at the limit,
  so November and December showed no 401(k) and no match. Most plans spread the limit instead
  (a percentage set to last the year, so every paycheck keeps its match).
- Pyggy now decides each year from that year's paychecks: if take-home rose after the date the
  answer would reach the limit (by at least a quarter of the contribution), it stopped early;
  otherwise the limit is spread over the year's paychecks. A year with nothing to go on follows
  the latest year that has.
- Each year gets its own setting and its own IRS limit (2025 and 2026 differ).

## Fewer review questions (2026-12-23)

- Not asked any more, because the bank already names them and Pyggy counts them: money out the
  bank calls investing, ATM cash, app payments to people (Venmo, Zelle), and bank fee refunds
  (now a refund of the fee).
- Today counts questions, not transactions: one per question and payee. Every unmatched card
  payment is one question (is there a card you pay that isn't linked?), since Plaid gives them no
  payee and their wording changes each time.
- Answering with "Remember" ticked (ticked by default when others share the question) tags all
  the others waiting on it too. Today's Open goes straight to the list, flagged ones first, and
  flagged ones no longer fall past the 300-row cut.

## Town and state suggestions while typing (2026-12-23)

- No online API: suggest-as-you-type services would get every keystroke, and OpenStreetMap's
  free search forbids autocomplete. Pyggy bundles the Census Bureau's 2024 Gazetteer names
  instead (public domain; places plus working township governments, ~41,000 names), built by
  `scripts/update_reference_data.py places`. Instant, offline, nothing typed leaves the computer.
- Used by Add a town (Buy a home), the setup towns question and Household's state box (which takes
  "NJ" or "New Jersey" and keeps the code).
- Saving a FRED or Tiingo key now syncs right away; RentCast's key says it's used only when you
  look for homes. "Last used" says "Not yet" instead of a dash when a key is saved but unused.

## Home search filters (2026-12-23)

- RentCast's listing search takes ranges (price, bedrooms, bathrooms, size, lot, year built, days
  on market) and home types. One search returns up to 500 homes for one request, so filters
  don't save requests; they keep a busy town's matches inside the 500.
- Sent with a search: home types, price range and fewest bedrooms. Left empty, the highest price
  is what you can afford in that town, taken back to an asking price with its % over asking,
  plus 10% so near misses show (marked over your limit). Applied on screen, free, to the saved
  homes: every filter, so changing bathrooms, size, lot, year or days listed costs nothing. A
  home missing a figure isn't hidden for it.
- The 7-day cache is per town and filters: a search with other filters is a new search.
- Pool, air conditioning, garage and yard aren't in RentCast's listings (only in its per-home
  property records, one request each), so there's no filter for them; the card says so and
  points to lot size for a yard.
- The card lives on Buy a home, next to the towns and results; Connections lists what's sent.

## Any month on Where it went's year screen; market what-if starts at 0% (2026-12-23)

- The "This year" screen has a "Showing" picker: the year so far, or any month this year or last
  that has spending. A month uses the same layout (mix bar, fun facts, a card per category); each
  card keeps the whole year's twelve bars with the picked month standing out, so the month sits
  in its year. Per-month pace is left off for a single month.
- The market what-if (Retirement and Investments) starts at 0%, today's market, instead of −20%.

## Household's Save keeps setup's answers (2026-12-23)

- Saving Household replaced the whole profile with the form's seven fields, dropping every setup
  answer it doesn't show (401(k) per paycheck and match, kids' ages, homes, take-home, whether
  setup was done...). Without the 401(k) answer, Retirement's limits showed 0%. Save now changes
  only the form's fields (the partner's details merge the same way).
- Lost answers are still in setting_history; restoring them on a real database needs the
  person's OK.

## Investing from the bank, by rule (2026-12-23)

- Money out counts as investing when the bank calls it investing, when it goes to a broker Pyggy
  knows by name (the list now also has Interactive Brokers, Webull, Firstrade, tastytrade, Ally
  Invest, Public, T. Rowe, Edward Jones, Ameriprise, Morgan Stanley, J.P. Morgan Self-Directed,
  Principal, John Hancock, Voya, Guideline, Raymond James, and the words "brokerage" and "IRA
  contrib"), or when it's a regular transfer: the same place in 3+ different months, most for
  one amount, each $100 or more. Checks (a monthly check is usually rent), app payments to people
  and ATM cash never count as regular transfers. A person's tag or rule always wins.

## Setup asks the 401(k) as a share of pay (2026-12-23)

- "What share of each paycheck goes to your 401(k), and what's the match?": e.g. 10% with a
  match of 4%. Most people know the percentage, and it's what the plan is set to. Pyggy turns it
  into dollars a paycheck from yearly pay before tax and how often pay lands. Older answers in
  dollars a paycheck still work.

## What each account is, and whose (canvas "First run and states")

- **One type, the person's.** Every account now stores Plaid's type and subtype exactly as
  sent (`plaid_type`, `plaid_subtype`), the person's answer to "What it is" (`kind`, one of
  the menu's choices, `finance_core.models.AccountKind`), the owner (person 1, person 2,
  joint, someone else) and whether it counts. `AccountType` and the tax treatment follow from
  the answer through one table (`KIND_TYPES`). Only the sync step reads Plaid's type.
- **One mapping table, no guessing.** `connectors/plaid/mapping.PLAID_KINDS` maps a specific
  Plaid (type, subtype) to exactly one choice. A missing, general ("loan", "other") or
  unknown subtype leaves the menu on "Choose a type". Nothing looks at the bank's name, the
  account's name or the balance. Kept strict on purpose: 457(b), SEP and SIMPLE IRAs, cash
  management, prepaid and Coverdell accounts are asked about, because they don't match one
  menu choice exactly. A Roth 401(k) fills in "401(k) or 403(b)" with Roth tax, and stays
  Roth while that choice is kept.
- **Prefilled counts, unknown doesn't.** A new account whose subtype names one choice counts
  with that choice while Pyggy asks the person to confirm it (as on setup's check page, where
  prefilled rows count toward "Net worth so far"). An account nobody knows the type of isn't
  counted, except one Plaid says is a loan or credit, which counts as money owed while they
  choose which kind. "I'm not sure" is an answer: the account is left out of every total
  (net worth, spending, cash, investments) and listed in Needs you.
- **Left out means left out everywhere.** These accounts join the joint-copy mechanism
  (`snapshot.left_out`: "type", "someone_else"), so every tab is built without them.
- **Owner.** Starts as the person whose keys linked it. Joint counts once in Together and by
  share in each person's view, as before. "Someone else" (a parent's or a child's account)
  starts uncounted; turning "Count it" on counts it in Together only. For one's own accounts
  "Count it" keeps its old meaning (in or out of net worth).
- **Asked wherever a new account appears.** Setup's check step ("What is each account?")
  shows both menus for every account and can't finish (no Skip) until each has an answer.
  After setup, a new account (at a bank already linked too) appears in a "What are these
  accounts, and whose?" card on Accounts and in Needs you on Today. Typed-in accounts and
  file imports ("A new account…" in the import dialog) ask the same two questions in their
  dialog. Typed-in accounts also offer home, car and RSUs, which banks never send.
- **The choice wins.** A sync never changes an answered account's kind, type, tax treatment,
  owner, name or counting. Plaid's type and subtype are refreshed; if they change from what
  Plaid said when the person answered, Pyggy asks ("changed") and keeps their choice.
- **Accounts saved before this version.** Migration 7 keeps a type that names one choice and
  asks about the rest: a plain loan, "retirement" (401(k) or IRA?), and a linked "other"
  (Pyggy's own guess). Those still count as before while asked, except a linked "other",
  whose side isn't known. On the first sync after, a kept type Plaid disagrees with is asked
  about too. The copy made before a migration is now kept 30 days, not removed on the next
  launch, so a problem that shows up later can still be undone. Tested only on made-up
  temporary databases.
- **Money owed is subtracted once,** whatever sign the bank sends: balances of anything the
  person said is owed are made positive before any tab uses them, and net worth takes the
  absolute value.
- **The answer decides, not the name:** a 401(k) is the "401(k) or 403(b)" choice (payroll
  money, the dividend card, the market what-if), never an account named "401"; a bill is a
  card payment from the payment's kind, not from "card" in its name; any payment to money
  owed is a loan payment; a card payment needs a card on one side.
- **A mortgage is matched to a home** in Accounts ("What each one is…", Which home). The home
  then shows the linked balance, and its by-hand mortgage is archived so the loan counts once.
- **Fixed on the way:** adding a real property crashed (a transaction inside a transaction).
  `Database.transaction` now joins an open one.
- **Part 2 (app updates) is not built.** Waiting for the owner's OK on the packaging and
  update method.

## Adding a goal (2026-12-23)

- "Add a goal…" is a primary button beside the Goals title and on the Your goals card, and with
  no goals a "No goals yet" card explains what goals are for with "Add your first goal…".
- The form asks for the goal's name, target, saved so far, each month, an optional date and,
  with two people, whose it is (Both or a name). It replaces one comma-separated line.

## Every tab, the same numbers (2026-12-23)

The owner: "When I'm looking at homes the number should match up with what I see
everywhere." Every figure shown on more than one tab is now worked out once in
`build_app_snapshot` and passed along. `tests/viewmodels/test_cross_tab_consistency.py`
checks each one on the sparse first-sync household (two years of spending) and the sample
household in all three views (Together, each person). Made-up data only.

**Inventory** (figure: where it's shown; before this change)

| Figure | Shown on | Before |
|---|---|---|
| Net worth | Today, Finances (tile, accounts list, chart), Net worth (tile, chart, "up ... since"), Retirement (plan vs actual), assistant | Net worth's chart and "up ... since" used balances stamped later today; the tile didn't |
| Cash (checking and savings) | Buy a home (cash to close), Net worth's cash band, assistant | Same, except the chart point above |
| Spending in a usual month | Your profile ("All spending in a normal month"), runway, Buy a home (emergency fund), Suggestions, Retirement (spending a year), setup, assistant | Two figures: Your profile's normal month, and a plain 6-month average (counting months with only part of the history) everywhere else |
| This month so far | Today (left to spend), Finances, This month, Where it went, Recurring and owed, Your profile, assistant | Matched |
| On pace | Finances (summary, chart), This month (tile, summary, how it's worked out), assistant | Two figures: Finances used "typical rest of month", This month "bills to come + daily rate" |
| Budget | Today, Finances, This month, assistant | Matched |
| Take-home a month | Your profile ("You bring home"), Suggestions, Where it went (large purchases), setup | Suggestions averaged the last 6 months counting months with no pay ($517 on a first sync); Where it went used 180 days ÷ 6 |
| Rent | Finances and This month (Rent budget), Buy a home | Buy a home: the middle of 12 months, before the partner's share, called "rent" |
| Invested now | Retirement, Buy a home, Investments, Today's holdings, Goals, assistant | Matched |
| Invested this year / by month | Retirement (year by year, IRA column), Money invested, Finances (This year, By month), savings rate, Net worth ("Invested"), Your profile (biggest month), assistant | Three figures: money in by month (Retirement, Finances This year), the accounts' own records (Money invested, savings rate, biggest month, assistant) and cash moved (Net worth). Finances' By month fell back to cash moved for a month with none |
| IRA contributions | Retirement's limit card, Goals' limits, Retirement's IRA column | Card $6,996, column $0 (monthly transfers counted as brokerage) |
| 401(k) in one person's view | Retirement, Finances, limits | The other person's paychecks were counted in each view |
| Investing a month | Retirement, When to quit, Buy a home, assistant | Matched |
| Savings rate | Retirement tile and sentence | Tile and sentence used different invested figures |
| "Enough" and its year | Today (Mondays), Retirement, Goals, When to quit, assistant, Buy a home ("keep renting") | Buy a home used its own 7% growth, 2.5% inflation, 25×, no college draws or ticks, and counted years from January |
| Emergency fund | Buy a home, setup's answer, Suggestions | Buy a home always kept 6 months, whatever the household chose |
| Monthly cost limit | Buy a home (assumptions, towns, listings) | Matched (one `monthly_limit()`) |
| Goals' saved | Goals, assistant | Matched |
| Holdings count | Investments (Value tile, cost tile, note) | Tile counted positions (9) while the table merged them (6) |
| Spent this month, before paybacks | Where it went's year screen | Same words as This month's after-paybacks figure |

**Decisions**

- **Usual month of spending** (`Profile.usual_spending`): Your profile's normal month once
  Pyggy is sure of every category (typed figures win); before that, the average of the full
  months so far; with none, the average of the complete months that have spending. The runway
  (`cash_runway(usual=...)`), Buy a home, Suggestions, the assistant and Retirement's spending
  a year (12 usual months, when no goal is typed) all read it.
- **On pace** is "spent so far + bills still to come + everyday spending at this month's
  rate", worked out once in `build_finances` (`FinancesView.pace_breakdown`). Finances' chart
  and sentence now give the figure This month explains line by line.
- **Take-home a month** is `Profile.take_home_month` (this year's full months, 3 or more).
  Before that it's the setup answer (each person's own in their view), else the average of
  months pay was seen in. Suggestions, Where it went and setup read it.
- **Money in by month is the one invested figure.** Money invested now shows it (its "By
  account" table becomes "By kind of account", since bank transfers aren't tied to one
  account); savings rate, the biggest month for investing, Retirement's year by year, the
  assistant and Finances' By month all use it. Net worth's "Invested" is it less money taken
  out to the bank, so the market's share stays right after a withdrawal.
- **Money arriving in an IRA is an IRA contribution** in money in by month, as the limit
  tracker already counted it (never the same money twice when a limit-sized transfer is
  also recognised).
- **One person's view counts only their own paychecks'** 401(k), match and HSA; the profile
  uses the same paycheck settings as the snapshot, so the two people add up to Together.
- **Buy a home's rent** is rent in a usual month from the same months as the Rent budget.
  When a partner pays part, it's the whole rent and says "household rent" (Finances shows the
  part you pay). Before Pyggy is sure of Rent, both use the middle of the last 12 months.
- **Buy a home starts from Retirement:** its growth, inflation, "enough" multiple, college
  draws and the two ticks, looking as far ahead, with years counted from today. "Keep
  renting" reaches "enough" in the year Retirement and Today show.
- **Buy a home keeps the cushion the household chose** in setup (6 months if not asked), of
  a usual month, and says how many months.
- **Nothing after now counts:** the Net worth chart uses balances up to now, like the tile.
- **Investments counts the rows it shows:** "N holdings", "N without a cost" and the note
  count merged rows (a fund in two accounts is one).
- **Deliberately different, so labelled:** Where it went's year screen counts purchases
  before friends pay you back and now says so in its sentence; This month and Finances count
  after. "Typical month" (usual spending) and "this month so far" keep their own names.
  Finances' "This year" starts where pay history starts and says "Since {month}"; By month's
  "Year so far" adds every month.

**Left over**

- Where it went's "{amount} less than by this day in {last month}" compares this month after
  paybacks with last month's same days before them.
- When paycheck settings exist, a second person's 401(k) records are still skipped in
  Together (`invested_by_month` skips every workplace plan, not just the payroll one).
- The sample household stamps today's balances at 23:00 UTC, so before then every tab shows
  the month-end balances (now consistently).
- `RetirementData.monthly_history` still comes from cash flow; nothing shows it.

## App updates (Part 2: free only, no paid signing)

The user approved "whatever option exists where I don't have to pay. This is open source."
The design is the canvas page "First run and states", note "App updates" and Settings > App
updates. How to release and sign is in `docs/releasing.md`.

- **Signed manifest, free:** each GitHub release carries `latest.json`, with the version, up
  to three "What's new" lines (release-note lines starting New or Fixed), a security flag,
  and each system's download URL, size and SHA-256. Next to it is `latest.json.sig`, an
  Ed25519 signature of the exact bytes. The app checks it against a public key built into
  the app (`src/pyggy/updates/keys.py`), so a checksum from the same server never vouches
  for itself. A version that isn't newer is never offered, and the check is repeated just
  before installing.
- **New dependency: `cryptography`** (Apache-2.0/BSD, free and widely used). It was already
  in the lock file through `keyring` on Linux, and is now a direct dependency for every
  system.
- **Two public keys, primary and backup,** so the key can be replaced later. Both are
  **placeholders** until the maintainer runs `scripts/sign_release.py new-key`. Until then
  no update verifies, and the daily check logs that and stays quiet. Tests make their own
  key pair at test time.
- **The private key** is never in the repo, the app or CI. The maintainer keeps it offline:
  in a password manager with an offline backup (or in the computer's own password store
  with `--keyring`). They sign on their own computer after the script has rechecked every
  download against CI's `SHA256SUMS.txt` and `latest.unsigned.json`. CI only builds the
  unsigned manifest. Installed copies look only at the latest *published* release, so
  nothing is offered until it's signed and the pre-release is published.
- **One version source:** `src/pyggy/__init__.py`. `pyproject.toml` reads it
  (`dynamic = ["version"]`), and CI stops if the tag doesn't match it.
- **Privacy:** the check sends only `Pyggy/<version> (<Windows|macOS|Linux>)` in the
  User-Agent, with a fresh connection and no cookies. A test checks the exact headers.
  Settings says that GitHub sees the computer's IP address. Checks run only with your own
  data open, not in the sample household.
- **Timing:** at most once a calendar day, after a refresh finishes (the morning sync), plus
  Check now. The Settings switch turns the daily check off. A failed check is logged and
  nothing is shown; only Check now adds one muted line in Settings. Later = 3 days.
  Skip = until the next version (offered under "What's new", as in the design). A security
  fix = "Remind me tomorrow" (1 day), with no Skip. A version skipped earlier is offered
  again if it's re-released as a security fix.
- **Never during a sync, import, setup or backup:** the card waits while a refresh is
  running, any background work is running (imports and backups use it), setup fills the
  window, or a dialog is open. If one starts while the card is up, the card steps aside.
- **"Download updates ahead of time"** (from the design, off by default) downloads after
  the daily check and goes straight to "Ready to restart". It still asks before installing.
- **How Pyggy was installed:** each build writes `pyggy-install.json`: `windows` and
  `macos` through the PyInstaller spec (`PYGGY_INSTALL_KIND`), `appimage` and `deb` by
  their Linux scripts, since both use one PyInstaller folder. No marker means source or
  unknown. Only Windows, macOS and AppImage update themselves, and only when their folder
  is writable. Everything else shows "Open the download page".
- **The backup before installing** goes through the backup module
  (`storage/backup.snapshot_database`): a full `sqlcipher_export` encrypted with the *same*
  key, then opened and compared table by table. It isn't a passphrase backup, so a failed
  update can put it back with a plain file copy, without asking for anything and without
  writing a new secret anywhere. It lives in the data folder (`updates/backups`), and the
  latest one is kept.
- **The helper is the kept copy of the old version** (`updates/previous/<version>`), run as
  `--apply-update`. It isn't in the way of the install. On Windows it runs from outside the
  install folder, so the installer can overwrite it. It waits for Pyggy to close, installs,
  then runs the new version once as `--verify-update`, with no window. The new version must
  import its screens, pass the SQLCipher self-test, open the database (which runs its
  database changes), and read every key the old version could (names noted beforehand,
  never values). Any failure, crash or timeout means the old app and the backup go back,
  and the old version opens with "The update didn't work".
- **Locked with a password:** the new version's check can't open the data without the
  password. It checks the rest, then finishes after unlocking. If its database changes fail
  then, or it can't read the keys, the kept old copy is started with `--rollback-update`.
- **Helper stopped part way** (power cut): the next start sees the unfinished plan. On the
  old version it puts the backup back and says the update didn't work. On the new version
  it finishes the check after opening. A start while the helper is still working says
  "Pyggy is updating" and closes.
- **"When I close Pyggy"** backs up and hands over as Pyggy closes, and doesn't open Pyggy
  again (the design note). The Windows installer runs with `/VERYSILENT /CURRENTUSER` into
  the same folder. The last two downloaded installers are kept, so the previous version can
  be installed again by hand.
- **macOS** gets `Pyggy-<version>-macos.zip` (made with `ditto`) as a release asset beside
  the `.dmg`. It's unpacked with `ditto` and swapped with a rename in the same folder.
  There's no paid Apple signing.
- **Card states beyond the design:** "There isn’t room for the update" (full disk) and
  "Pyggy didn’t install this update … couldn’t back up your data first". Both use the
  design's wording pattern and say that nothing has changed.
- **Tests** use fakes only: a fake GitHub (offline, cut-off and tampered downloads), fake
  Windows, macOS and AppImage installs in temporary folders, a fake new version, and a
  made-up household database. Every failure test checks that the old version is in place,
  opens with the same rows and note, and that the password-store entries are unchanged.
  A test-wide guard makes every update check in the test suite fail with "no internet".

## Whose each bank is (Connections, 2026-12-24)

A partner's banks can be linked with person 1's keys, which made every account person 1's
and gave Connections no way to say otherwise.

- **A "Whose" menu on each linked bank:** person 1, person 2 or Joint. It shows when a
  partner is named in setup or Household, even before they own an account. Choosing sets
  every account at that bank sign-in, except ones marked someone else's (a parent's or a
  child's stay out of the totals). Every tab and the person switch already go by each
  account's owner, so nothing else needed changing. Whose keys made the link (which Plaid
  keys and tokens it uses) is unchanged.
- **Mixed:** when a bank's accounts belong to different people the menu says "Mixed".
  Choosing a person then asks first, because it replaces choices made account by account.
  The Accounts tab stays the place to set accounts one at a time. "Someone else" isn't
  offered for a whole bank.
- **No new database column:** whose a bank is comes from its accounts (the one owner they
  share). New accounts at that bank get that owner on the next sync. With no shared owner
  they fall back to whose keys linked it, as before.
- **Two sign-ins at the same bank** (two Vanguards) show their accounts' endings after the
  name ("Vanguard ••1111, ••2222") and list their accounts on hover.
- **Owner menus elsewhere offer the partner** once a partner is named, not only once they
  own an account (the Accounts questions, typed-in accounts, setup's check).
- **Found while building it:** Qt hands a StrEnum menu item's data back as plain text, so
  `isinstance(x, Owner)` or `x is Owner.…` on `currentData()` was always false. The owner
  menu on Accounts, the Type menu in the review answer dialog, the manual-account owner,
  and Household's pay frequency all lost the choice. They now read through
  `ui/combo.enum_data`, with tests that go through the menus themselves.

## Search all towns at once (Buy a home, 2026-12-24)

Searching meant picking a town, then searching, one town at a time.

- **One button, "Search all towns…"**, searches every watched town. Each town gets its own
  top price: what's affordable there after its usual % over asking, unless a price is set
  in What you're looking for.
- **Asks first and says the cost:** how many RentCast requests it will use, how many are
  used in the last 31 days, and which towns were searched recently with the same settings
  and won't use one. Every town fresh: nothing is sent and it says so.
- **Not automatic when settings change.** Changing a filter changes the search, and each
  town costs a request out of 40 a month, so a search on every change would use them up.
  Settings save on their own, and the next "Search all towns" sends them.
- **Running out part way:** towns go in the order they're listed. When the monthly limit is
  reached, the rest are skipped, before anything is sent for them, and listed in the
  message. One town failing (a server error) doesn't stop the others. A rejected key stops
  at once, rather than failing once per town.
- **Homes for sale** shows every town's homes with a Town column. Clicking a town still
  narrows the list to it.

## RentCast never charges (2026-12-24)

RentCast asks for a card even for its free plan (50 requests a month) and charges for
requests past 50.

- **50 is a hard ceiling.** Pyggy's limit (40 to start) can be set from 0 to 50 and no
  higher. A higher number saved by an older version is read as 50. Requests are counted
  over any 31 days, which covers every billing month, and counted before they're sent.
  One search is one request, with no paging.
- **Said up front:** the RentCast steps on Connections, the usage note there, and setup's
  towns and addresses questions all say a card is asked for and that Pyggy keeps under
  the free 50.
- **What the cap can't cover:** the same key used from another computer, or outside
  Pyggy. Each copy of Pyggy counts only its own requests.

## Buy a home: rent paid by check, town limits, and keeping every home seen (2026-12-24)

- **Rent paid by check** isn't in the Rent category, so with no usual month of Rent
  purchases, Buy a home's rent was the median of mostly empty months: $0, and so a $0
  limit. Now the order is: the Rent usual month, then the housing cost given in setup, then
  the median of Rent purchases. With rent still unknown, the default limit is 28% of the
  household's gross monthly income, never $0.
- **Each town's "Your limit"** (the most you could pay there) only needs the limit, down
  payment, rate and the town's tax rate. It was worked out only when the town had a
  typical price, so towns without Zillow prices showed "–".
- **Every sighting of a home is kept:** `listing_history` (migration 8, append-only, in the
  encrypted database) gets one row per home per search: price, status, days on the market,
  HOA. `listings` still holds each home as last seen. The migration copies in the homes
  already saved, as they were last seen. Nothing here leaves the computer.

## Mac builds: macOS 14 and newer, on a pinned builder (2026-12-24)

- **macOS 14 is the oldest supported Mac.** PySide6 6.12's Mac wheels need it, so the earlier
  "macOS 12+" was never true for these builds. The app says so itself
  (`LSMinimumSystemVersion`), and llama.cpp is built for the same version
  (`MACOSX_DEPLOYMENT_TARGET`), not for whatever the build machine runs.
- **The builder is pinned to `macos-15`.** GitHub removed `macos-14` on 2026-11-02, which is
  why 0.6.1 has no Mac download. When GitHub announces the end of `macos-15`, move the pin.
