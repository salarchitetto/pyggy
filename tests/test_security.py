"""Keys stay in the OS keychain and never reach logs, errors or other accounts."""

import logging
import os
import stat
import sys
import types

import pytest

from pyggy.redact import RedactingFilter, redact
from pyggy.storage import secrets as sec


def test_redact_urls_headers_and_plaid_tokens() -> None:
    url = "GET https://api.stlouisfed.org/fred/series?series_id=MORTGAGE30US&api_key=abc123def"
    assert "abc123def" not in redact(url) and "series_id=MORTGAGE30US" in redact(url)
    assert "tok999" not in redact("Authorization: Token tok999")
    assert "k-77" not in redact('{"X-Api-Key": "k-77"}')
    assert "zz" not in redact('{"secret": "zz", "client_id": "cid1"}')
    assert "cid1" not in redact('{"secret": "zz", "client_id": "cid1"}')
    token = "-".join(["access", "sandbox", "1234abcd", "12ab", "34cd", "56ef", "1234567890ab"])
    assert token not in redact(f"failed for {token}")
    assert redact("Spent $54.20 at the grocer") == "Spent $54.20 at the grocer"


def test_log_records_are_redacted() -> None:
    record = logging.LogRecord(
        "httpx",
        logging.WARNING,
        __file__,
        1,
        "request %s",
        ("https://x.test/?api_key=SECRET1",),
        None,
    )
    RedactingFilter().filter(record)
    assert "SECRET1" not in record.getMessage()


def test_http_loggers_are_quiet(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PYGGY_DATA_DIR", str(tmp_path))
    from pyggy.logging_setup import setup_logging

    root = logging.getLogger()
    before = list(root.handlers)
    setup_logging()
    try:
        assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    finally:
        for h in root.handlers[len(before) :]:
            root.removeHandler(h)
            h.close()


def test_api_errors_are_redacted() -> None:
    from pyggy.connectors.http import ApiError

    err = ApiError("FRED", 400, "bad request for api_key=LEAKME")
    assert "LEAKME" not in str(err)


class _Plain:
    priority = 10


def _fake_backend(module: str, priority: float = 5) -> object:
    cls = type("Keyring", (), {"priority": priority, "__module__": module})
    return cls()


def test_only_os_keychains_are_accepted(monkeypatch) -> None:
    plain = _fake_backend("keyrings.alt.file", priority=99)
    secret_service = _fake_backend("keyring.backends.SecretService", priority=5)
    import keyring.backend

    monkeypatch.setattr(keyring.backend, "get_all_keyring", lambda: [plain, secret_service])
    assert sec.secure_backend() is secret_service  # higher-priority plain text is ignored
    monkeypatch.setattr(keyring.backend, "get_all_keyring", lambda: [plain])
    assert sec.secure_backend() is None
    assert not sec.KeyringSecretStore.available()
    with pytest.raises(sec.SecretStoreError):
        sec.KeyringSecretStore().get("anything")


def test_windows_credentials_stay_on_this_machine(monkeypatch) -> None:
    win = _fake_backend("keyring.backends.Windows")
    import keyring.backend

    monkeypatch.setattr(keyring.backend, "get_all_keyring", lambda: [win])
    assert sec.secure_backend() is win
    assert win.persist == "local machine"  # type: ignore[attr-defined]


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_data_folder_and_files_are_owner_only(tmp_path, monkeypatch) -> None:
    from pyggy import paths
    from pyggy.storage.db import connect
    from pyggy.storage.keys import new_key

    folder = tmp_path / "data"
    monkeypatch.setenv("PYGGY_DATA_DIR", str(folder))
    paths.data_dir()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    db = connect(folder / "p.db", new_key())
    db.close()
    assert stat.S_IMODE((folder / "p.db").stat().st_mode) == 0o600


def test_no_secret_names_in_the_database_schema() -> None:
    from pyggy.storage import migrations

    text = " ".join(str(v) for v in vars(migrations).values() if isinstance(v, (str, tuple, list)))
    for word in ("api_key", "client_secret", "access_token"):
        assert word not in text.lower()


del sys, types, _Plain
