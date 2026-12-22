"""Pre-commit guard: block files that may hold real financial data or secrets.

Data files (.csv, .xlsx, .ofx, .qfx, .db ...) are allowed only under
``tests/fixtures/``, ``demo/`` and ``src/reference_data/``, which must contain
fictional or public data only. Any staged text file is also scanned for
Plaid / API secrets and long account-number-like digit runs.
"""

from __future__ import annotations

import re
import sys
from pathlib import PurePosixPath

DATA_SUFFIXES = {
    ".csv",
    ".tsv",
    ".xlsx",
    ".xls",
    ".ofx",
    ".qfx",
    ".qif",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".pyggy-backup",
    ".pdf",
}
ALLOWED_DATA_DIRS = ("tests/fixtures/", "demo/", "src/pyggy/reference_data/", "docs/")
SECRET_PATTERNS = [
    (re.compile(r"access-(sandbox|development|production)-[0-9a-f-]{36}"), "Plaid access token"),
    (re.compile(r"(?i)plaid[_-]?secret\s*[:=]\s*['\"]?[0-9a-f]{30}"), "Plaid secret"),
    (
        re.compile(r"(?i)(api[_-]?key|secret|token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{24,}['\"]"),
        "hard-coded credential",
    ),
    (re.compile(r"(?<![\d.])\d{12,17}(?![\d.])"), "long digit run (account or card number?)"),
]
SCAN_SKIP = ("uv.lock",)


def check(paths: list[str]) -> list[str]:
    problems: list[str] = []
    for raw in paths:
        path = PurePosixPath(raw.replace("\\", "/"))
        posix = path.as_posix()
        if path.suffix.lower() in DATA_SUFFIXES and not posix.startswith(ALLOWED_DATA_DIRS):
            problems.append(f"{posix}: data file outside {', '.join(ALLOWED_DATA_DIRS)}")
            continue
        if posix.endswith(SCAN_SKIP) or posix == "scripts/check_no_financial_data.py":
            continue
        try:
            with open(raw, encoding="utf-8") as fh:
                text = fh.read()
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if "pyggy: allow-secret-scan" in line:
                continue
            for pattern, label in SECRET_PATTERNS:
                if pattern.search(line):
                    problems.append(f"{posix}:{lineno}: possible {label}")
    return problems


def main(argv: list[str]) -> int:
    problems = check(argv)
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(
            "\nBlocked: remove the data/secret, or mark a false positive with the comment "
            "'pyggy: allow-secret-scan' on that line.",
            file=sys.stderr,
        )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
