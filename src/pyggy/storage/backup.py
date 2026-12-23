"""Encrypted, passphrase-protected backups for moving to a new computer (decision 29).

A backup is a SQLCipher database keyed by the passphrase. SQLCipher stretches the
passphrase with PBKDF2-HMAC-SHA512. The backup holds a full copy of the data plus:

- ``backup_meta``: app and schema version, and when the backup was made;
- ``backup_secrets``: kept empty. Nothing secret is ever exported (user rule, round 7):
  API keys and Plaid access tokens live only in the OS keychain of the computer that made
  them. On a new computer you paste your keys again and link each bank again (which uses
  Plaid logins). Old backups that still hold tokens restore them into the keychain.

The database key itself is never exported. Restoring creates a new key on the new computer.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import sqlcipher3

from pyggy import __version__
from pyggy.storage.codec import to_ts, ts
from pyggy.storage.db import Database, _raw_key_pragma, connect, utcnow
from pyggy.storage.migrations import LATEST_VERSION, apply_migrations, current_version
from pyggy.storage.secrets import TOKEN_PREFIX, SecretStore

MIN_PASSPHRASE_LENGTH = 10
BACKUP_SUFFIX = ".pyggy-backup"


class WrongPassphraseError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class BackupInfo:
    created_at: datetime
    app_version: str
    schema_version: int
    secret_count: int


def _secrets_to_export(store: SecretStore) -> dict[str, str]:
    """Nothing: keys and tokens never leave the OS keychain."""
    del store
    return {}


def export_backup(
    db: Database,
    destination: Path,
    passphrase: str,
    store: SecretStore,
) -> BackupInfo:
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(f"use a passphrase of at least {MIN_PASSPHRASE_LENGTH} characters")
    if destination.exists():
        raise FileExistsError(destination)
    secrets = _secrets_to_export(store)
    created = utcnow()
    schema = current_version(db.conn)
    tmp = destination.with_name(destination.name + ".partial")
    tmp.unlink(missing_ok=True)
    db.execute("ATTACH DATABASE ? AS backup KEY ?", (str(tmp), passphrase))
    try:
        db.execute("SELECT sqlcipher_export('backup')")
        db.execute("CREATE TABLE backup.backup_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.executemany(
            "INSERT INTO backup.backup_meta VALUES (?, ?)",
            [
                ("created_at", ts(created) or ""),
                ("app_version", __version__),
                ("schema_version", str(schema)),
            ],
        )
        db.execute(
            "CREATE TABLE backup.backup_secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        db.executemany("INSERT INTO backup.backup_secrets VALUES (?, ?)", list(secrets.items()))
    finally:
        db.execute("DETACH DATABASE backup")
    os.replace(tmp, destination)
    from pyggy.paths import make_private

    make_private(Path(destination))
    return BackupInfo(created, __version__, schema, len(secrets))


def _attach(conn: object, source: Path, passphrase: str, alias: str) -> None:
    if not source.is_file():
        raise FileNotFoundError(source)
    try:
        conn.execute(f"ATTACH DATABASE ? AS {alias} KEY ?", (str(source), passphrase))  # type: ignore[attr-defined]
    except sqlcipher3.DatabaseError as exc:
        raise WrongPassphraseError("wrong passphrase, or not a pyggy backup") from exc


def read_backup_info(source: Path, passphrase: str) -> BackupInfo:
    conn = sqlcipher3.connect(":memory:")
    try:
        conn.execute("PRAGMA cipher_log_level = NONE")
        _attach(conn, source, passphrase, "b")
        return _read_info(conn, "b")
    finally:
        conn.close()


def _read_info(conn: object, schema: str) -> BackupInfo:
    execute = conn.execute  # type: ignore[attr-defined]
    try:
        meta = dict(execute(f"SELECT key, value FROM {schema}.backup_meta").fetchall())
        count = execute(f"SELECT count(*) FROM {schema}.backup_secrets").fetchone()[0]
    except sqlcipher3.DatabaseError as exc:
        raise WrongPassphraseError("wrong passphrase, or not a pyggy backup") from exc
    created = to_ts(meta.get("created_at"))
    if created is None:
        raise WrongPassphraseError("not a pyggy backup (missing metadata)")
    return BackupInfo(created, meta["app_version"], int(meta["schema_version"]), int(count))


def restore_backup(
    source: Path, passphrase: str, target: Path, new_key_hex: str, store: SecretStore
) -> BackupInfo:
    """Restore into ``target``, encrypted with ``new_key_hex``.

    Any existing database at ``target`` is kept, renamed with a ``.before-restore-<time>``
    suffix. Restored secrets are written to ``store``.
    """
    staging = target.with_name(target.name + ".restoring")
    for leftover in (staging, Path(f"{staging}-wal"), Path(f"{staging}-shm")):
        leftover.unlink(missing_ok=True)
    db = connect(staging, new_key_hex, migrate=False)
    try:
        db.execute("PRAGMA foreign_keys = OFF")
        _attach(db.conn, source, passphrase, "b")
        info = _read_info(db.conn, "b")
        if info.schema_version > LATEST_VERSION:
            raise RuntimeError("this backup was made by a newer pyggy; update first")
        secrets = dict(db.execute("SELECT name, value FROM b.backup_secrets").fetchall())
        db.execute("SELECT sqlcipher_export('main', 'b')")
        db.execute("DETACH DATABASE b")
        db.execute("DROP TABLE backup_meta")
        db.execute("DROP TABLE backup_secrets")
        apply_migrations(db.conn, ts(utcnow()) or "")
        db.execute("PRAGMA foreign_keys = ON")
        problems = db.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise RuntimeError(f"restored data failed integrity checks: {problems[:3]}")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except BaseException:
        db.close()
        for leftover in (staging, Path(f"{staging}-wal"), Path(f"{staging}-shm")):
            leftover.unlink(missing_ok=True)
        raise
    db.close()

    if target.exists():
        stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
        os.replace(target, target.with_name(f"{target.name}.before-restore-{stamp}"))
    for suffix in ("-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)
    os.replace(staging, target)
    for name, value in secrets.items():
        store.set(name, value)
    # Banks whose token didn't come along must be linked again on this computer.
    db = connect(target, new_key_hex)
    try:
        for (conn_id,) in db.execute("SELECT id FROM connections").fetchall():
            if not store.get(TOKEN_PREFIX + conn_id):
                db.execute(
                    "UPDATE connections SET status = 'disconnected' WHERE id = ?", (conn_id,)
                )
    finally:
        db.close()
    return info


# -- the backup taken just before an app update ---------------------------------------------
def snapshot_database(db: Database, destination: Path, key_hex: str) -> None:
    """Copy the whole database to ``destination``, encrypted with the same key.

    Used before an app update. Unlike a passphrase backup it can be put back by a plain file
    copy, so a failed update can restore it without asking for anything, and no new secret is
    written anywhere. The key stays where it is (keychain or password).
    """
    _raw_key_pragma(key_hex)  # validates: 64 hex characters only
    tmp = destination.with_name(destination.name + ".partial")
    tmp.unlink(missing_ok=True)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.execute("ATTACH DATABASE ? AS snap KEY ?", (str(tmp), f"x'{key_hex}'"))
    try:
        db.execute("SELECT sqlcipher_export('snap')")
    finally:
        db.execute("DETACH DATABASE snap")
    os.replace(tmp, destination)
    from pyggy.paths import make_private

    make_private(destination)


def verify_snapshot(snapshot: Path, key_hex: str, expected: dict[str, int]) -> None:
    """Open the snapshot and check it: integrity, and the same rows in every table."""
    from pyggy.storage.migrations import table_counts

    db = connect(snapshot, key_hex, migrate=False)
    try:
        result = db.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"the backup failed its integrity check: {result}")
        counts = table_counts(db.conn)
    finally:
        db.close()
    if counts != expected:
        raise RuntimeError("the backup doesn't hold the same rows as the database")


def restore_snapshot(snapshot: Path, target: Path) -> None:
    """Put an update snapshot back as the database. The snapshot itself is kept."""
    if not snapshot.is_file():
        raise FileNotFoundError(snapshot)
    tmp = target.with_name(target.name + ".restoring")
    tmp.unlink(missing_ok=True)
    import shutil

    shutil.copyfile(snapshot, tmp)
    for suffix in ("-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)
    os.replace(tmp, target)
    from pyggy.paths import make_private

    make_private(target)
