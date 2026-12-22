"""Back up now, weekly backups and Delete all data (round 10).

Backups are encrypted with a passphrase the person chooses, kept in the computer's password
store so Back up now and weekly backups can run without asking. A lost passphrase can't be
recovered. Backups hold no keys or tokens.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from pyggy.storage.backup import BACKUP_SUFFIX, export_backup
from pyggy.storage.db import Database, utcnow
from pyggy.storage.repos import planning
from pyggy.storage.secrets import BACKUP_PASSPHRASE, SecretStore

KEEP_AUTOMATIC = 8
WEEKLY = timedelta(days=7)


class NoPassphraseError(RuntimeError):
    """Back up now needs a passphrase first."""


def backup_now(
    db: Database, secrets: SecretStore, folder: Path, now: datetime | None = None
) -> tuple[Path, datetime]:
    passphrase = secrets.get(BACKUP_PASSPHRASE)
    if not passphrase:
        raise NoPassphraseError("choose a backup passphrase first")
    now = now or utcnow()
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"pyggy-{now.astimezone():%Y-%m-%d-%H%M%S}{BACKUP_SUFFIX}"
    info = export_backup(db, dest, passphrase, secrets)
    planning.set_setting(db, "last_backup_at", info.created_at.isoformat())
    planning.set_setting(db, "backup_folder", str(folder))
    backups = sorted(folder.glob(f"pyggy-*{BACKUP_SUFFIX}"))
    for old in backups[:-KEEP_AUTOMATIC]:
        old.unlink(missing_ok=True)
    return dest, info.created_at


def last_backup(db: Database) -> datetime | None:
    raw = planning.get_setting(db, "last_backup_at", None)
    return datetime.fromisoformat(raw) if raw else None


def weekly_due(db: Database, secrets: SecretStore, now: datetime | None = None) -> bool:
    if not planning.get_setting(db, "weekly_backup", False) or not secrets.get(BACKUP_PASSPHRASE):
        return False
    last = last_backup(db)
    return last is None or (now or utcnow()) - last >= WEEKLY


def delete_everything(db_path: Path, salt: Path, secrets: SecretStore) -> list[str]:
    """Remove the database (and its working files and safety copies), its key and every saved
    key and token. Backups and exports saved elsewhere are not touched."""
    removed: list[str] = []
    candidates = [db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm"), salt]
    candidates += list(db_path.parent.glob(f"{db_path.name}.before-*"))
    for path in candidates:
        if path.exists():
            path.unlink()
            removed.append(path.name)
    for name in secrets.names():
        secrets.delete(name)
        removed.append(f"key: {name}")
    return removed
