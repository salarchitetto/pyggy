"""The public keys that updates must be signed with.

Only the *public* halves are here. The private signing key is never in the repo, the app or
CI: the maintainer keeps it offline (see docs/releasing.md) and signs ``latest.json`` on
their own computer.

PLACEHOLDERS. Until the maintainer generates the real keys with
``python scripts/sign_release.py new-key`` and pastes the public halves below, no update can
be verified, so Pyggy never offers one: the daily check logs "not signed by a trusted key"
and stays quiet. Tests generate their own key pair at test time.

There are two so the key can be replaced later: sign with the primary; if it's ever lost or
leaked, sign with the backup and ship a release that names a new backup.
"""

from __future__ import annotations

import base64

PRIMARY_PUBLIC_KEY = "PLACEHOLDER-PRIMARY-ED25519-PUBLIC-KEY"
BACKUP_PUBLIC_KEY = "PLACEHOLDER-BACKUP-ED25519-PUBLIC-KEY"
KEY_BYTES = 32


def decode_key(text: str) -> bytes | None:
    """The raw 32-byte key, or None for a placeholder or anything malformed."""
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (ValueError, TypeError):
        return None
    return raw if len(raw) == KEY_BYTES else None


def trusted_keys() -> tuple[bytes, ...]:
    """The usable built-in keys. Empty while both are placeholders."""
    keys = (decode_key(PRIMARY_PUBLIC_KEY), decode_key(BACKUP_PUBLIC_KEY))
    return tuple(k for k in keys if k is not None)
