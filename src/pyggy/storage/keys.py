"""The database key: random and held in the keychain, or derived from a passphrase.

- **Keychain (default):** a random 256-bit key is created on first run and stored in the OS
  keychain. The app opens without asking for anything.
- **Passphrase (fallback, or by choice):** the key is derived with scrypt from the passphrase
  and a random salt kept beside the database. The salt is not secret.
"""

from __future__ import annotations

import hashlib
import secrets
from pathlib import Path

from pyggy.storage.secrets import DB_KEY, SecretStore

KEY_BYTES = 32
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1  # about 32 MiB and a fraction of a second


def new_key() -> str:
    return secrets.token_hex(KEY_BYTES)


def get_or_create_keychain_key(store: SecretStore) -> tuple[str, bool]:
    """Return (hex key, created_now)."""
    existing = store.get(DB_KEY)
    if existing:
        return existing, False
    key = new_key()
    store.set(DB_KEY, key)
    return key, True


def derive_passphrase_key(passphrase: str, salt_file: Path) -> str:
    if not passphrase:
        raise ValueError("passphrase must not be empty")
    if salt_file.exists():
        salt = salt_file.read_bytes()
    else:
        salt = secrets.token_bytes(16)
        salt_file.write_bytes(salt)
        from pyggy.paths import make_private

        make_private(salt_file)
    key = hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=128 * 1024 * 1024,
        dklen=KEY_BYTES,
    )
    return key.hex()
