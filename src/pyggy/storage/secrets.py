"""Secrets (database key, API keys, Plaid access tokens) live in the OS keychain.

``keyring`` cannot list entries, so the *names* (never the values) are kept in an index
entry. Backups use the index to find what to carry over.
"""

from __future__ import annotations

import json
from typing import Protocol

SERVICE = "pyggy"
INDEX_NAME = "__index__"

DB_KEY = "db-key"
PLAID_CLIENT_ID = "plaid-client-id"
PLAID_SECRET_SANDBOX = "plaid-secret-sandbox"
PLAID_SECRET_PRODUCTION = "plaid-secret-production"
TIINGO_KEY = "tiingo-api-key"
FRED_KEY = "fred-api-key"
RENTCAST_KEY = "rentcast-api-key"
BACKUP_PASSPHRASE = "backup-passphrase"  # for Back up now and weekly backups
TOKEN_PREFIX = "token:"  # per-connection access tokens, e.g. "token:<connection id>"
API_KEY_NAMES = frozenset(
    {
        PLAID_CLIENT_ID,
        PLAID_SECRET_SANDBOX,
        PLAID_SECRET_PRODUCTION,
        PLAID_CLIENT_ID + ":2",  # person 2's own Plaid account
        PLAID_SECRET_SANDBOX + ":2",
        PLAID_SECRET_PRODUCTION + ":2",
        TIINGO_KEY,
        FRED_KEY,
        RENTCAST_KEY,
        # The assistant's cloud keys, one per provider (pyggy.assistant.providers).
        "assistant_anthropic_key",
        "assistant_openai_key",
        "assistant_gemini_key",
        "assistant_openrouter_key",
    }
)


class SecretStoreError(RuntimeError):
    """The keychain is missing, locked or refused the request."""


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...
    def names(self) -> list[str]: ...


class MemorySecretStore:
    """For tests and the demo. Nothing persists."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        self._data[name] = value

    def delete(self, name: str) -> None:
        self._data.pop(name, None)

    def names(self) -> list[str]:
        return sorted(self._data)


# Only the operating system's own protected stores are accepted. Anything else keyring might
# pick up (plain-text or file-based backends from keyrings.alt, the null backend, unknown
# third-party plugins) is refused, and pyggy then keeps keys in memory only for the session.
SECURE_BACKENDS = {
    "keyring.backends.SecretService": "Secret Service (GNOME Keyring, KeePassXC)",
    "keyring.backends.libsecret": "Secret Service (libsecret)",
    "keyring.backends.kwallet": "KWallet",
    "keyring.backends.macOS": "macOS Keychain",
    "keyring.backends.Windows": "Windows Credential Manager",
}


def _is_secure(backend: object) -> bool:
    return type(backend).__module__ in SECURE_BACKENDS


def secure_backend() -> object | None:
    """The highest-priority OS keychain that is available, or None.

    On Windows, credentials are saved with *local machine* persistence: they stay on this
    computer and are never copied to other machines by a roaming or enterprise profile
    (keyring's default is "enterprise"). They're protected by Windows (DPAPI) under the
    user's login. On macOS, items go into the login keychain and are not synchronised to
    iCloud. On Linux, items go into the Secret Service collection unlocked at login.
    """
    from keyring.backend import get_all_keyring

    candidates = [kr for kr in get_all_keyring() if _is_secure(kr)]
    if not candidates:
        return None
    best = max(candidates, key=lambda kr: kr.priority)
    if type(best).__module__ == "keyring.backends.Windows":
        best.persist = "local machine"  # type: ignore[attr-defined]
    return best


class KeyringSecretStore:
    def __init__(self, service: str = SERVICE) -> None:
        self.service = service
        self._backend: object | None = None

    def backend(self) -> object:
        if self._backend is None:
            self._backend = secure_backend()
            if self._backend is None:
                raise SecretStoreError("No secure OS keychain is available.")
        return self._backend

    def describe(self) -> str:
        return SECURE_BACKENDS.get(type(self.backend()).__module__, "OS keychain")

    def _call(self, fn_name: str, *args: str) -> str | None:
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            result: str | None = getattr(self.backend(), fn_name)(self.service, *args)
        except PasswordDeleteError:
            return None
        except (KeyringError, RuntimeError) as exc:
            raise SecretStoreError(f"OS keychain unavailable: {exc}") from exc
        return result

    def get(self, name: str) -> str | None:
        return self._call("get_password", name)

    def set(self, name: str, value: str) -> None:
        self._call("set_password", name, value)
        if name != INDEX_NAME:
            names = set(self.names()) | {name}
            self._call("set_password", INDEX_NAME, json.dumps(sorted(names)))

    def delete(self, name: str) -> None:
        self._call("delete_password", name)
        names = set(self.names()) - {name}
        self._call("set_password", INDEX_NAME, json.dumps(sorted(names)))

    def names(self) -> list[str]:
        raw = self._call("get_password", INDEX_NAME)
        return list(json.loads(raw)) if raw else []

    @staticmethod
    def available() -> bool:
        """True only when one of the OS's own protected keychains can be used."""
        try:
            return secure_backend() is not None
        except Exception:
            return False
