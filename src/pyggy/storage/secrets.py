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
TOKEN_PREFIX = "token:"  # per-connection access tokens, e.g. "token:<connection id>"
API_KEY_NAMES = frozenset(
    {
        PLAID_CLIENT_ID,
        PLAID_SECRET_SANDBOX,
        PLAID_SECRET_PRODUCTION,
        TIINGO_KEY,
        FRED_KEY,
        RENTCAST_KEY,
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


class KeyringSecretStore:
    def __init__(self, service: str = SERVICE) -> None:
        self.service = service

    def _call(self, fn_name: str, *args: str) -> str | None:
        import keyring
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            result: str | None = getattr(keyring, fn_name)(self.service, *args)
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
        import keyring
        from keyring.backends import fail

        return not isinstance(keyring.get_keyring(), fail.Keyring)
