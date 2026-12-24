# Releasing Pyggy, and signing app updates

Pyggy checks for updates once a day and installs one only after a click. Every update is
checked against a **signature made with a key that only the maintainer holds**, using the
public key built into the app. A checksum from the same server isn't enough on its own,
because whoever could swap the download could swap the checksum too. Everything here is
free: Ed25519 signatures through the `cryptography` package. There is no paid code signing
and no signing service.

## What's where

| Thing | Where | Secret? |
| --- | --- | --- |
| Version number | `src/pyggy/__init__.py` (`__version__`), the only place. `pyproject.toml`, the builds and CI read it from there. | no |
| Public keys (primary and backup) | `src/pyggy/updates/keys.py` | no |
| **Private signing key** | **Offline, with the maintainer only.** Never in the repo, the app, CI or a GitHub secret. | **yes** |
| `latest.unsigned.json`, `SHA256SUMS.txt` | Attached to each release by CI | no |
| `latest.json`, `latest.json.sig` | Signed by the maintainer, then attached to the release | no |

## Once: make the keys

Done on 2026-12-24: the real public keys are in `src/pyggy/updates/keys.py`, and 0.6.0 is
the first version that carries them. Without usable keys no copy of Pyggy can verify an
update, so it never offers one. These steps are kept for making new keys later.

1. On your own computer, make two keys: a primary and a backup.

   ```sh
   uv run python scripts/sign_release.py new-key --out ~/pyggy-keys/pyggy-signing.pem
   uv run python scripts/sign_release.py new-key --out ~/pyggy-keys/pyggy-signing-backup.pem
   ```

   Each command asks twice for a passphrase to encrypt the key file (use one), writes it
   readable only by you, and prints the public key. It also writes the public half beside it
   as a `.pub` file (`pyggy-signing.pub`), which is safe to read or share. The script refuses
   to write a key inside the repo folder.

   If you'd rather not keep a file, `--keyring` stores the key in your computer's own
   password store, under `pyggy-release-signing`. That is a separate entry from the app's
   own keys. Even then, keep an offline backup as in step 3.

2. Paste the two printed public keys into `src/pyggy/updates/keys.py`
   (`PRIMARY_PUBLIC_KEY` and `BACKUP_PUBLIC_KEY`), then commit and release as usual. Only
   versions that carry the real keys can check updates, so the first release with real
   keys is installed by hand.

3. **Keep the private keys safe:**
   - Put each `.pem` file, with its passphrase, in your password manager (1Password,
     Bitwarden, KeePassXC and so on) as an attached file or secure note.
   - Keep one offline copy too, for example on a USB stick in a drawer, or printed. The
     backup key belongs in a different place from the primary.
   - Never add either key to the repo, a GitHub secret, CI, a cloud drive that syncs by
     itself, or a chat.

## Each release

1. Set the version in `src/pyggy/__init__.py`. Write the release notes with up to three
   lines starting **New:** or **Fixed:**. These become "What's new" in the app, for example:

   ```
   - New: two people can each link their own banks
   - Fixed: a joint account could be counted twice
   ```

2. Tag and push (`v1.2.3`). CI then:
   - checks that the tag matches `__version__`;
   - builds the Windows installer, the macOS `.dmg` and `Pyggy-<version>-macos.zip` (the
     zip is what updates use), and the Linux AppImage and `.deb`;
   - writes `pyggy-install.json` into each build, which tells the app how it was installed;
   - attaches the builds, `SHA256SUMS.txt` and an **unsigned** `latest.unsigned.json` to a
     *pre-release*.

   CI never sees the private key.

3. On your computer, download every file of the release into one folder, then sign:

   ```sh
   gh release download v1.2.3 --dir ~/pyggy-release-1.2.3
   uv run python scripts/sign_release.py sign --dir ~/pyggy-release-1.2.3 \
       --key-file ~/pyggy-keys/pyggy-signing.pem --notes notes.md
   ```

   Add `--security` when the release fixes a security problem. The card then says so,
   can't be skipped, and can only be put off for a day.

   The script recomputes the SHA-256 of every download and stops if any differs from
   `SHA256SUMS.txt` or from CI's `latest.unsigned.json`. It also stops if the key isn't one
   of the keys built into the app. Then it writes `latest.json` and `latest.json.sig`.

4. Upload the two files with the command the script prints
   (`gh release upload v1.2.3 latest.json latest.json.sig --clobber`), then publish the
   release (un-tick "pre-release"). Installed copies only look at the **latest published**
   release, so nothing is offered until you've signed and published.

## If a key is lost or leaked

- **Primary lost or leaked:** sign the next release with the **backup** key. In that same
  release, put a new key in `PRIMARY_PUBLIC_KEY` and remove the old one. If the old key
  leaked, also mark the release `--security`, so people move to it quickly.
- **Both lost:** installed copies can't verify any new update. Publish a release that
  people install by hand (they get "Open the download page" in Settings), with new keys.

## What the app does with an update

The code is in `src/pyggy/updates/`:

1. **Check** (`check.py`). Once a day at most, after the morning sync, plus "Check now" in
   Settings. It sends only the app version and the operating system, in the User-Agent.
   GitHub sees the computer's IP address, as any website does, and Settings says so. A
   failed check is logged and nothing is shown.
2. **Verify** (`manifest.py`). `latest.json` must carry a valid signature from a built-in
   key. A version that isn't newer is never offered.
3. **Download** (`download.py`). The size and SHA-256 must match the signed manifest, or
   the file is deleted. It also stops on a full disk or a cut-off download.
4. **Before closing** (`apply.prepare`). Pyggy lets any sync finish, backs up the database
   and checks the backup opens and holds the same rows, notes which keys it can read (names
   only), and keeps a copy of the installed app.
5. **Helper** (`apply.run_helper`, run by the kept copy). It installs the update, then runs
   the new version with `--verify-update`. The new version must start, run its database
   changes, and read every key the old version could. If any step fails, the helper puts
   the old version and the backup back, and Pyggy says so when it opens.

How each system installs:

- **Windows:** the per-user installer runs silently into the same folder. Downloaded
  installers are kept in the data folder under `updates/downloads`.
- **macOS:** the zip is unpacked, then Pyggy.app is swapped and the old one kept. If
  Applications isn't writable, Pyggy shows "Open the download page".
- **Linux AppImage:** the new file is downloaded next to the old one, made runnable, then
  renamed over it.
- **`.deb`, running from source, or a folder Pyggy can't write:** Pyggy shows "Open the
  download page".
