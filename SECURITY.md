# Security

pyggy handles bank data and API keys, so these are firm rules, not goals.

## Where things live

| What | Where | Protection |
|---|---|---|
| Your financial data | One database file in your user data folder | Encrypted with SQLCipher (AES-256). On Linux and macOS the folder and files are owner-only (700/600) |
| The database key | The OS password store | Random 256-bit key. If no password store is available, it's derived from a passphrase you type (scrypt) and never saved |
| API keys (Plaid, RentCast, Tiingo, FRED) | The OS password store only | Never in the database, a config file, a log, a backup or an export |
| Plaid access tokens (one per linked bank) | The OS password store only | Never in a backup or export. After restoring on a new computer you link each bank again, which uses Plaid logins |
| Logs | `pyggy.log` in the data folder, local only | Owner-only; events and errors only, with keys and tokens redacted |

### OS password stores accepted

- **Linux:** Secret Service (GNOME Keyring, KeePassXC) or KWallet
- **macOS:** login Keychain (items are not synced to iCloud)
- **Windows:** Credential Manager, with *local machine* persistence, so credentials never roam
  to other computers through enterprise or roaming profiles

Any other keyring backend is refused, including plain-text and encrypted-file backends from
`keyrings.alt`, the null backend and unknown plugins. With no accepted store, keys are held in
memory for the session only.

## What leaves your computer

Only requests you set up yourself, sent directly to each service with your own key: Plaid,
RentCast, Tiingo, FRED and Zillow Research's public file. There is no pyggy server, no
telemetry, no crash reporting and no account. pyggy never scrapes websites.

## Backups and exports

- **Encrypted backups** are a SQLCipher copy of your data, keyed by a passphrase you choose
  (PBKDF2-HMAC-SHA512). They never contain API keys, Plaid access tokens or the database key.
- **CSV and PDF exports** are not encrypted, and pyggy warns you before writing them. They never
  contain keys or tokens.

## Things pyggy can't protect against

- Malware or another program running as your user can read what you can read, including your
  unlocked password store.
- Unsigned builds: until releases are code-signed, check that you downloaded them from this
  repository's Releases page.

## Reporting a vulnerability

Please use GitHub's **private vulnerability reporting** (the **Security** tab → **Report a
vulnerability**). Don't open a public issue for security problems.
