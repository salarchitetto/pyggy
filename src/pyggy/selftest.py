"""Startup self-test for the native dependencies the frozen build must carry.

Run with ``pyggy --self-test``. It checks that SQLCipher encrypts and that the OS
keychain can store and return a secret, then prints one line per check.
"""

from __future__ import annotations

import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

SELFTEST_SERVICE = "pyggy-selftest"


def check_sqlcipher() -> str:
    import sqlcipher3

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "selftest.db"
        key = secrets.token_hex(32)
        conn = sqlcipher3.connect(str(path))
        conn.execute(f"PRAGMA key = \"x'{key}'\"")
        conn.execute("CREATE TABLE t (v TEXT)")
        conn.execute("INSERT INTO t VALUES ('ok')")
        conn.commit()
        version = conn.execute("PRAGMA cipher_version").fetchone()[0]
        conn.close()

        if b"SQLite format 3" in path.read_bytes()[:16]:
            raise RuntimeError("database file is not encrypted")

        wrong = sqlcipher3.connect(str(path))
        wrong.execute("PRAGMA cipher_log_level = NONE")  # the failure below is expected
        wrong.execute(f"PRAGMA key = \"x'{secrets.token_hex(32)}'\"")
        try:
            wrong.execute("SELECT count(*) FROM t").fetchone()
        except sqlcipher3.DatabaseError:
            pass
        else:
            raise RuntimeError("wrong key opened the database")
        finally:
            wrong.close()

        right = sqlcipher3.connect(str(path))
        right.execute(f"PRAGMA key = \"x'{key}'\"")
        value = right.execute("SELECT v FROM t").fetchone()[0]
        right.close()
        if value != "ok":
            raise RuntimeError("could not read back data")
    return f"SQLCipher {version}"


def check_keyring() -> str:
    from pyggy.storage.secrets import secure_backend

    backend: Any = secure_backend()
    if backend is None:
        raise RuntimeError("no secure OS keychain (plain-text backends are refused)")
    name = f"probe-{secrets.token_hex(4)}"
    value = secrets.token_hex(16)
    backend.set_password(SELFTEST_SERVICE, name, value)
    try:
        if backend.get_password(SELFTEST_SERVICE, name) != value:
            raise RuntimeError("keychain returned a different value")
    finally:
        backend.delete_password(SELFTEST_SERVICE, name)
    return f"{type(backend).__module__}.{type(backend).__name__}"


def check_qt() -> str:
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion

    return f"PySide6 {pyside_version} / Qt {qVersion()}"


def check_imports() -> str:
    """Modules loaded lazily at runtime must still be bundled in the frozen build."""
    import importlib

    names = [
        "httpx",
        "openpyxl",
        "pyggy.connectors.plaid.connector",
        "pyggy.importers.networth_sheet",
        "pyggy.demo.household",
        "pyggy.ui.main_window",
    ]
    for name in names:
        importlib.import_module(name)
    from pyggy import reference

    years = sorted(reference.tax_years())
    if not years or not reference.nj_towns() or reference.scf_peers() is None:
        raise RuntimeError("reference data is missing from the build")
    return f"{len(names)} modules; tax years {years[0]}-{years[-1]}"


CHECKS: dict[str, Callable[[], str]] = {
    "qt": check_qt,
    "sqlcipher": check_sqlcipher,
    "keyring": check_keyring,
    "imports": check_imports,
}


def run_selftest() -> int:
    failures = 0
    for name, check in CHECKS.items():
        try:
            print(f"PASS {name}: {check()}")
        except Exception as exc:  # report every failure, never crash
            failures += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    return 1 if failures else 0
