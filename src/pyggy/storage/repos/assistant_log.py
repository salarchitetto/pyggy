"""What was sent to cloud models, word for word (after redaction). Kept in the encrypted
database so the person can check it; deletable. Nothing is logged for local models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from pyggy.storage.codec import ts
from pyggy.storage.db import Database, utcnow


@dataclass(frozen=True)
class Sent:
    id: int
    provider: str
    model: str
    sent_at: datetime
    payload: str
    input_tokens: int
    output_tokens: int


def record(
    db: Database,
    provider: str,
    model: str,
    payload: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    db.execute(
        "INSERT INTO assistant_sent (provider, model, sent_at, payload, input_tokens, "
        "output_tokens) VALUES (?, ?, ?, ?, ?, ?)",
        (provider, model, ts(utcnow()), payload, input_tokens, output_tokens),
    )


def list_sent(db: Database, limit: int = 200) -> list[Sent]:
    rows = db.execute(
        "SELECT id, provider, model, sent_at, payload, input_tokens, output_tokens "
        "FROM assistant_sent ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [Sent(r[0], r[1], r[2], datetime.fromisoformat(r[3]), r[4], r[5], r[6]) for r in rows]


def clear(db: Database, provider: str | None = None) -> None:
    if provider is None:
        db.execute("DELETE FROM assistant_sent")
    else:
        db.execute("DELETE FROM assistant_sent WHERE provider = ?", (provider,))
