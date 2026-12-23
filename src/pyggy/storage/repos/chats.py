"""The assistant's past chats, in the encrypted database on this computer."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from pyggy.storage.codec import ts
from pyggy.storage.db import Database, utcnow


@dataclass(frozen=True)
class Chat:
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Message:
    id: int
    chat_id: str
    role: str  # "user" or "assistant"
    text: str
    answer: dict[str, Any] | None  # the figures and pieces it had, for showing it again
    person: int | None
    model: str
    created_at: datetime


def new_chat(db: Database, title: str) -> str:
    cid = f"chat-{uuid.uuid4().hex[:12]}"
    now = ts(utcnow())
    db.execute(
        "INSERT INTO chats (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (cid, title.strip()[:120] or "New chat", now, now),
    )
    return cid


def add_message(
    db: Database,
    chat_id: str,
    role: str,
    text: str,
    answer: dict[str, Any] | None = None,
    person: int | None = None,
    model: str = "",
) -> int:
    now = ts(utcnow())
    cur = db.execute(
        "INSERT INTO chat_messages (chat_id, role, text, answer_json, person, model, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            chat_id,
            role,
            text,
            json.dumps(answer, ensure_ascii=False) if answer is not None else None,
            person,
            model,
            now,
        ),
    )
    db.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now, chat_id))
    return int(cur.lastrowid)


def list_chats(db: Database, search: str = "") -> list[Chat]:
    """Newest first; ``search`` looks in questions and answers."""
    sql = "SELECT id, title, created_at, updated_at FROM chats WHERE deleted_at IS NULL"
    params: tuple[Any, ...] = ()
    if search.strip():
        sql += " AND (title LIKE ? OR id IN (SELECT chat_id FROM chat_messages WHERE text LIKE ?))"
        like = f"%{search.strip()}%"
        params = (like, like)
    rows = db.execute(sql + " ORDER BY updated_at DESC", params).fetchall()
    return [
        Chat(r[0], r[1], datetime.fromisoformat(r[2]), datetime.fromisoformat(r[3])) for r in rows
    ]


def messages(db: Database, chat_id: str) -> list[Message]:
    rows = db.execute(
        "SELECT id, chat_id, role, text, answer_json, person, model, created_at "
        "FROM chat_messages WHERE chat_id = ? ORDER BY id",
        (chat_id,),
    ).fetchall()
    return [
        Message(
            r[0],
            r[1],
            r[2],
            r[3],
            json.loads(r[4]) if r[4] else None,
            r[5],
            r[6],
            datetime.fromisoformat(r[7]),
        )
        for r in rows
    ]


def delete(db: Database, chat_id: str) -> None:
    """Hidden at once; Undo brings it back until the next launch purges it."""
    db.execute("UPDATE chats SET deleted_at = ? WHERE id = ?", (ts(utcnow()), chat_id))


def undo_delete(db: Database, chat_id: str) -> None:
    db.execute("UPDATE chats SET deleted_at = NULL WHERE id = ?", (chat_id,))


def delete_all(db: Database) -> None:
    db.execute("DELETE FROM chat_messages")
    db.execute("DELETE FROM chats")


def purge(db: Database, keep: str, now: datetime | None = None) -> None:
    """Drop deleted chats, and old ones under "For 30 days" ("until quit" is done on quit)."""
    now = now or utcnow()
    gone = [r[0] for r in db.execute("SELECT id FROM chats WHERE deleted_at IS NOT NULL")]
    if keep == "30 days":
        cutoff = ts(now - timedelta(days=30))
        gone += [r[0] for r in db.execute("SELECT id FROM chats WHERE updated_at < ?", (cutoff,))]
    for cid in set(gone):
        db.execute("DELETE FROM chat_messages WHERE chat_id = ?", (cid,))
        db.execute("DELETE FROM chats WHERE id = ?", (cid,))
