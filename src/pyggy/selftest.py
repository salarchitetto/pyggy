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


def check_assets() -> str:
    """Icon, mascot and fonts must be inside the build."""
    import pyggy

    base = Path(pyggy.__file__).parent
    needed = [
        base / "resources" / "icon.png",
        base / "ui" / "design" / "pyggy-tokens.json",
    ]
    missing = [str(p.relative_to(base)) for p in needed if not p.is_file()]
    fonts = list((base / "ui" / "design" / "fonts").glob("*.ttf"))
    if missing or not fonts:
        raise RuntimeError(f"missing: {', '.join(missing) or 'fonts'}")
    return f"{len(needed)} files, {len(fonts)} fonts"


def check_builtin_model() -> str:
    """llama.cpp (the built-in assistant model) loads. Its shared libraries must be in the
    build; the model itself is downloaded later, so it isn't needed here."""
    import llama_cpp

    info = llama_cpp.llama_print_system_info()
    text = info.decode() if isinstance(info, bytes) else str(info)
    return f"llama.cpp {llama_cpp.__version__} ({text.split('|')[0].strip() or 'cpu'})"


CHECKS: dict[str, Callable[[], str]] = {
    "qt": check_qt,
    "sqlcipher": check_sqlcipher,
    "keyring": check_keyring,
    "imports": check_imports,
    "assets": check_assets,
    "builtin-model": check_builtin_model,
}


def run_selftest(argv: list[str] | None = None) -> int:
    """One line per check. ``PYGGY_SELFTEST_SKIP=keyring`` skips checks (build machines with
    no keychain); ``--self-test-out=FILE`` also writes the report to a file, for Windows
    builds that have no console to print to."""
    import os
    import sys

    skip = {s.strip() for s in os.environ.get("PYGGY_SELFTEST_SKIP", "").split(",") if s.strip()}
    out_file = next(
        (a.split("=", 1)[1] for a in (argv or []) if a.startswith("--self-test-out=")), None
    )
    lines: list[str] = []
    failures = 0
    for name, check in CHECKS.items():
        if name in skip:
            lines.append(f"SKIP {name}")
            continue
        try:
            lines.append(f"PASS {name}: {check()}")
        except Exception as exc:  # report every failure, never crash
            failures += 1
            lines.append(f"FAIL {name}: {type(exc).__name__}: {exc}")
    report = "\n".join(lines) + "\n"
    if sys.stdout is not None:
        sys.stdout.write(report)
        sys.stdout.flush()
    if out_file:
        Path(out_file).write_text(report, encoding="utf-8")
    return 1 if failures else 0
