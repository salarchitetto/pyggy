"""Open the encrypted database."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sqlcipher3

from pyggy.storage.migrations import LATEST_VERSION, apply_migrations, current_version

KEEP_COPY_DAYS = 30  # how long the copy made before a migration is kept


class WrongKeyError(RuntimeError):
    """The key does not open this database, or the file isn't a pyggy database."""


def utcnow() -> datetime:
    return datetime.now(UTC)


def _raw_key_pragma(key_hex: str) -> str:
    if len(key_hex) != 64 or any(c not in "0123456789abcdef" for c in key_hex.lower()):
        raise ValueError("database key must be 64 hex characters")
    return f"PRAGMA key = \"x'{key_hex}'\""


class Database:
    """A thin wrapper around one SQLCipher connection.

    Every thread must open its own ``Database``, since a connection can't be shared across threads.
    """

    def __init__(self, conn: Any, path: Path | None) -> None:
        self.conn = conn
        self.path = path

    def execute(self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> Any:
        return self.conn.execute(sql, params)

    def executemany(self, sql: str, rows: list[tuple[Any, ...]]) -> Any:
        return self.conn.executemany(sql, rows)

    @contextmanager
    def transaction(self) -> Iterator[Database]:
        if self.conn.in_transaction:  # inside one already: part of it, all or nothing
            yield self
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def connect(path: Path | str, key_hex: str, *, migrate: bool = True) -> Database:
    """Open (or create) the database at ``path`` with a raw 256-bit key."""
    conn = sqlcipher3.connect(str(path), isolation_level=None, check_same_thread=True)
    conn.execute("PRAGMA cipher_log_level = NONE")
    conn.execute(_raw_key_pragma(key_hex))
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlcipher3.DatabaseError as exc:
        conn.close()
        raise WrongKeyError("could not open the database with this key") from exc
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA secure_delete = ON")
    from pyggy.paths import make_private

    for suffix in ("", "-wal", "-shm"):
        make_private(Path(f"{path}{suffix}"))
    db = Database(conn, Path(path) if str(path) != ":memory:" else None)
    if migrate:
        _migrate_safely(db, conn)
    return db


def _migrate_safely(db: Database, conn: Any) -> None:
    """Copy the (still encrypted) file before changing an existing database, restore the copy
    if anything goes wrong, and keep the copy for ``KEEP_COPY_DAYS`` in case something only
    shows later (an account type it moved, say). Older copies are removed on a launch."""
    import shutil
    import time

    path = db.path
    have = current_version(conn)
    pending = have < LATEST_VERSION
    if path is None or have == 0 or not pending:
        if path is not None and not pending:
            cutoff = time.time() - KEEP_COPY_DAYS * 86400
            for old in path.parent.glob(f"{path.name}.before-v*"):
                if old.stat().st_mtime < cutoff:
                    old.unlink(missing_ok=True)
        if pending:
            apply_migrations(conn, utcnow().isoformat())
        return
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    copy = path.with_name(f"{path.name}.before-v{LATEST_VERSION}")
    shutil.copy2(path, copy)
    os.utime(copy)  # dated now, so it's kept for KEEP_COPY_DAYS from the migration
    from pyggy.paths import make_private

    make_private(copy)
    try:
        apply_migrations(conn, utcnow().isoformat())
    except Exception:
        conn.close()
        for suffix in ("-wal", "-shm"):
            Path(f"{path}{suffix}").unlink(missing_ok=True)
        shutil.copy2(copy, path)
        raise
