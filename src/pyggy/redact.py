"""Remove secrets from text before it reaches a log, an error message or the screen.

Keys normally never get near a log, but URLs and error bodies can carry them (FRED takes its
key as ``?api_key=``). Everything written to the log file, and every API error message, goes
through :func:`redact`.
"""

from __future__ import annotations

import logging
import re

_PATTERNS = (
    # query or form parameters: api_key=..., token=..., secret=..., access_token=...
    re.compile(
        r"(?i)\b([\w-]*(?:api[_-]?key|token|secret|client[_-]?id|password)[\w-]*)"
        r"([\"']?\s*[=:]\s*[\"']?)([^\s&\"',;}]+)"
    ),
    # Authorization headers: "Token abc", "Bearer abc", "Basic abc"
    re.compile(
        r"(?i)\b(authorization|x-api-key)([\"']?\s*[:=]\s*[\"']?(?:token |bearer |basic )?)"
        r"([^\s\"',;]+)"
    ),
    # Plaid tokens and secrets by shape
    re.compile(
        r"()()\b((?:access|link|public)-(?:sandbox|production|development)-"
        r"[0-9a-f-]{8,})"
    ),
)
MASK = "[redacted]"


def redact(text: str) -> str:
    for pattern in _PATTERNS:
        text = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
    return text


class RedactingFilter(logging.Filter):
    """Redacts the formatted message (and any traceback) of every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        record.msg, record.args = redact(message), None
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True
