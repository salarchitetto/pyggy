"""Lock with a password (Settings > Your data).

Turning it on re-encrypts the database with a key derived from the password (scrypt, salt
beside the database) and removes the random key from the keychain, so Pyggy asks for the
password each time it opens. Nobody else has the password: if it's lost, the only way back
is a backup. Turning it off re-encrypts with a new random key kept in the keychain.
"""

from __future__ import annotations

import contextlib

from pyggy import paths
from pyggy.context import AppContext
from pyggy.storage.keys import derive_passphrase_key, new_key
from pyggy.storage.secrets import DB_KEY

MIN_PASSWORD = 8


def _rekey(ctx: AppContext, new_hex: str) -> None:
    db = ctx.open_db()
    try:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute(f"PRAGMA rekey = \"x'{new_hex}'\"")
    finally:
        db.close()
    ctx.key = new_hex


def is_locked() -> bool:
    return paths.salt_path().exists()


def set_password(ctx: AppContext, password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
    salt = paths.salt_path()
    old_salt = salt.read_bytes() if salt.exists() else None
    salt.unlink(missing_ok=True)
    key = derive_passphrase_key(password, salt)  # writes a fresh salt
    try:
        _rekey(ctx, key)
    except Exception:
        salt.unlink(missing_ok=True)
        if old_salt is not None:
            salt.write_bytes(old_salt)
        raise
    ctx.key_source = "passphrase"
    # An unreachable keychain still leaves the database locked by the password.
    with contextlib.suppress(Exception):
        ctx.secrets.delete(DB_KEY)


def remove_password(ctx: AppContext) -> None:
    key = new_key()
    ctx.secrets.set(DB_KEY, key)  # stored first, so a crash mid-way still opens
    _rekey(ctx, key)
    paths.salt_path().unlink(missing_ok=True)
    ctx.key_source = "keychain"
