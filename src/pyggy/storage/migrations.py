"""Versioned schema migrations. Append new ones, and never edit a released migration.

Money is stored as TEXT (exact ``Decimal`` strings). Datetimes are ISO-8601 TEXT in UTC.
Snapshot tables are **append-only**: triggers reject UPDATE and DELETE.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def _append_only(table: str) -> str:
    return f"""
CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table}
BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;
CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table}
BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;
"""


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        1,
        "initial schema",
        """
CREATE TABLE connections (
    id TEXT PRIMARY KEY,
    connector TEXT NOT NULL,            -- plaid, simplefin, csv, manual, demo
    institution TEXT NOT NULL DEFAULT '',
    external_id TEXT,                   -- e.g. Plaid item_id
    environment TEXT,                   -- sandbox / production
    status TEXT NOT NULL DEFAULT 'ok',  -- ok, needs_reauth, error, disconnected
    sync_cursor TEXT,                   -- provider cursor, e.g. /transactions/sync
    created_at TEXT NOT NULL,
    last_synced_at TEXT
);

CREATE TABLE accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    tax_treatment TEXT NOT NULL DEFAULT 'n/a',
    owner TEXT NOT NULL DEFAULT 'self',
    institution TEXT NOT NULL DEFAULT '',
    include_in_net_worth INTEGER NOT NULL DEFAULT 1,
    is_manual INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    connection_id TEXT REFERENCES connections(id),
    external_id TEXT,
    mask TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE balance_snapshots (
    id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    as_of TEXT NOT NULL,
    current TEXT NOT NULL,
    available TEXT,
    source TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL,
    UNIQUE (account_id, as_of, source)
);
CREATE INDEX balance_snapshots_account ON balance_snapshots (account_id, as_of);

CREATE TABLE transactions (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    posted TEXT NOT NULL,
    amount TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    merchant TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    provider_category TEXT NOT NULL DEFAULT '',
    pending INTEGER NOT NULL DEFAULT 0,
    pending_transaction_id TEXT,
    check_number TEXT,
    source TEXT NOT NULL DEFAULT '',
    removed INTEGER NOT NULL DEFAULT 0,  -- provider deleted it: hidden, kept for history
    first_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX transactions_account_date ON transactions (account_id, posted);

-- The user's own edits, kept apart so a provider re-sync never overwrites them.
CREATE TABLE transaction_overrides (
    transaction_id TEXT PRIMARY KEY REFERENCES transactions(id),
    kind TEXT,
    category TEXT,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE rules (
    id TEXT PRIMARY KEY,
    kind TEXT,
    category TEXT,
    merchant_contains TEXT,
    description_contains TEXT,
    account_id TEXT,
    direction TEXT NOT NULL DEFAULT 'any',
    min_amount TEXT,
    max_amount TEXT,
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE securities (
    id TEXT PRIMARY KEY,
    ticker TEXT,
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'equity',
    is_cash_equivalent INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE holding_snapshots (
    id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    security_id TEXT NOT NULL REFERENCES securities(id),
    as_of TEXT NOT NULL,
    quantity TEXT NOT NULL,
    price TEXT NOT NULL,
    price_as_of TEXT,
    cost_basis TEXT,
    source TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL,
    UNIQUE (account_id, security_id, as_of, source)
);

CREATE TABLE investment_transactions (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    date TEXT NOT NULL,
    type TEXT NOT NULL,
    amount TEXT NOT NULL,
    security_id TEXT REFERENCES securities(id),
    quantity TEXT NOT NULL DEFAULT '0',
    price TEXT,
    description TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT ''
);

CREATE TABLE prices (
    security_id TEXT NOT NULL REFERENCES securities(id),
    date TEXT NOT NULL,
    close TEXT NOT NULL,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (security_id, date, source)
);

CREATE TABLE networth_imports (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    row_count INTEGER NOT NULL
);
CREATE TABLE networth_history (
    import_id INTEGER NOT NULL REFERENCES networth_imports(id),
    date TEXT NOT NULL,
    actual TEXT,
    projected TEXT,
    PRIMARY KEY (import_id, date)
);

CREATE TABLE payroll_configs (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL,
    frequency TEXT NOT NULL,
    anchor_payday TEXT NOT NULL,
    gross_per_paycheck TEXT NOT NULL,
    employee_pretax TEXT NOT NULL DEFAULT '0',
    employee_roth TEXT NOT NULL DEFAULT '0',
    hsa_payroll TEXT NOT NULL DEFAULT '0',
    match_rate TEXT NOT NULL DEFAULT '0',
    match_cap_pct TEXT NOT NULL DEFAULT '0',
    annual_employee_limit TEXT,
    start TEXT,
    "end" TEXT
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,  -- JSON
    updated_at TEXT NOT NULL
);

CREATE TABLE sync_runs (
    id INTEGER PRIMARY KEY,
    connector TEXT NOT NULL,
    connection_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'running',  -- running, ok, error
    message TEXT NOT NULL DEFAULT ''
);
"""
        + _append_only("balance_snapshots")
        + _append_only("holding_snapshots")
        + _append_only("networth_history"),
    ),
)

MIGRATIONS += (
    Migration(
        2,
        "market data, listings, home values, API request log",
        """
-- Every outgoing request to a metered API, logged BEFORE it is sent (quota guard).
CREATE TABLE api_requests (
    id INTEGER PRIMARY KEY,
    service TEXT NOT NULL,
    at TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''   -- e.g. ticker or town; never secrets
);
CREATE INDEX api_requests_service_at ON api_requests (service, at);

-- Daily economic series, e.g. FRED MORTGAGE30US.
CREATE TABLE market_series (
    series_id TEXT NOT NULL,
    date TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (series_id, date, source)
);

CREATE TABLE listing_searches (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    query_key TEXT NOT NULL,          -- e.g. "Montclair|NJ"
    fetched_at TEXT NOT NULL,
    result_count INTEGER NOT NULL,
    total_count INTEGER
);
CREATE INDEX listing_searches_key ON listing_searches (provider, query_key, fetched_at);

CREATE TABLE listings (
    id TEXT PRIMARY KEY,              -- "<source>-<provider id>" or "manual-<uuid>"
    source TEXT NOT NULL,             -- rentcast, csv, manual
    address TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '',
    zip TEXT NOT NULL DEFAULT '',
    price TEXT,
    bedrooms TEXT,
    bathrooms TEXT,
    square_feet INTEGER,
    lot_size INTEGER,
    year_built INTEGER,
    property_type TEXT NOT NULL DEFAULT '',
    hoa_monthly TEXT,
    status TEXT NOT NULL DEFAULT '',
    listed_date TEXT,
    days_on_market INTEGER,
    url TEXT NOT NULL DEFAULT '',
    garage INTEGER,                   -- user-entered (not in RentCast listings)
    pool INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    hidden INTEGER NOT NULL DEFAULT 0
);

-- Zillow Home Value Index by region and month (downloaded on this machine).
CREATE TABLE home_values (
    source TEXT NOT NULL,             -- e.g. zillow_research_zhvi
    region_type TEXT NOT NULL,        -- city, zip
    region_name TEXT NOT NULL,
    state TEXT NOT NULL,
    county TEXT NOT NULL DEFAULT '',
    month TEXT NOT NULL,              -- YYYY-MM-DD as published
    value TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (source, region_type, region_name, state, month)
);
""",
    ),
)

MIGRATIONS += (
    Migration(
        3,
        "dividends per share, from the price service",
        """
-- Cash dividends per share on their ex-date (Tiingo divCash). Lets Today say when a fund
-- fell because it paid a dividend.
CREATE TABLE dividends (
    security_id TEXT NOT NULL REFERENCES securities(id),
    date TEXT NOT NULL,
    amount TEXT NOT NULL,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (security_id, date, source)
);
""",
    ),
)

MIGRATIONS += (
    Migration(
        4,
        "history: dated records, investment detail, owed, removable imports",
        """
-- Plaid investment subtype: contribution, match, dividend, reinvestment, fee... Kept so new
-- money, the employer match and reinvested dividends can be told apart.
ALTER TABLE investment_transactions ADD COLUMN subtype TEXT NOT NULL DEFAULT '';

-- Daily records that aren't balances or holdings: property values and loan balances.
-- Added once a day when the app syncs; never updated or deleted (gaps stay gaps).
CREATE TABLE daily_records (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                 -- property_value, loan_balance
    ref_id TEXT NOT NULL,               -- the property's id
    date TEXT NOT NULL,                 -- YYYY-MM-DD
    value TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',    -- you, rentcast, carried over
    recorded_at TEXT NOT NULL,
    UNIQUE (kind, ref_id, date, source)
);

-- Budgets, goals, profile and questionnaire answers as they were: one row per change.
CREATE TABLE setting_history (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL,
    value TEXT NOT NULL,                -- JSON, as saved
    changed_at TEXT NOT NULL
);
CREATE INDEX setting_history_key ON setting_history (key, changed_at);

-- Each questionnaire answer with the date it changed. Children: ages only, never names.
CREATE TABLE answer_history (
    id INTEGER PRIMARY KEY,
    question TEXT NOT NULL,
    value TEXT NOT NULL,                -- JSON
    changed_at TEXT NOT NULL
);

-- Who owes you. Never part of net worth.
CREATE TABLE owed (
    id TEXT PRIMARY KEY,
    who TEXT NOT NULL,
    amount TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    from_transaction_id TEXT,           -- "split this" purchase
    paid_transaction_id TEXT,           -- the money that came back
    created_at TEXT NOT NULL,
    paid_at TEXT
);

-- Imported net worth can be removed later, and can carry the four bands.
DROP TRIGGER IF EXISTS networth_history_no_delete;
ALTER TABLE networth_history ADD COLUMN cash TEXT;
ALTER TABLE networth_history ADD COLUMN investments TEXT;
ALTER TABLE networth_history ADD COLUMN property TEXT;
ALTER TABLE networth_history ADD COLUMN debts TEXT;
ALTER TABLE networth_imports ADD COLUMN skipped INTEGER NOT NULL DEFAULT 0;
""",
    ),
)

MIGRATIONS += (
    Migration(
        5,
        "two people: person 1 and person 2, links by person, joint accounts",
        """
-- Owners are person 1 and person 2 (never husband or wife); names live in settings.
UPDATE accounts SET owner = 'person1' WHERE owner = 'self';
UPDATE accounts SET owner = 'person2' WHERE owner = 'partner';
UPDATE payroll_configs SET owner = 'person1' WHERE owner = 'self';
UPDATE payroll_configs SET owner = 'person2' WHERE owner = 'partner';

-- Each bank sign-in belongs to the Plaid keys that made it: person 1 or person 2.
ALTER TABLE connections ADD COLUMN person INTEGER NOT NULL DEFAULT 1;

-- The same account linked by both people. answer: NULL (not asked yet: one copy counts),
-- 'yes' (joint: keep both links, count one copy) or 'no' (two separate accounts).
CREATE TABLE joint_pairs (
    account_a TEXT NOT NULL REFERENCES accounts(id),
    account_b TEXT NOT NULL REFERENCES accounts(id),
    answer TEXT,
    found_at TEXT NOT NULL,
    answered_at TEXT,
    PRIMARY KEY (account_a, account_b)
);
""",
    ),
)

MIGRATIONS += (
    Migration(
        6,
        "assistant: past chats, kept on this computer",
        """
-- The assistant's chats, in this encrypted database only. Each answer keeps the figures and
-- the date it had (answer_json), who it was about and which model wrote it. deleted_at makes
-- Undo possible; deleted chats are purged on the next launch.
CREATE TABLE chats (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    answer_json TEXT,
    person INTEGER,
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX chat_messages_chat ON chat_messages(chat_id, id);
""",
    ),
)

MIGRATIONS += (
    Migration(
        7,
        "what each account is, and whose",
        """
-- kind: the person's answer to "What it is" (canvas "What each account is, and whose"), or
-- Pyggy's prefill from a specific bank subtype until they answer. NULL: nobody knows yet.
-- answered_at: when the person answered both questions (NULL: ask). plaid_type and
-- plaid_subtype: exactly what Plaid sent, refreshed by each sync. answered_plaid: what Plaid
-- called it when they answered, so a later change is asked about, never applied.
ALTER TABLE accounts ADD COLUMN kind TEXT;
ALTER TABLE accounts ADD COLUMN answered_at TEXT;
ALTER TABLE accounts ADD COLUMN plaid_type TEXT;
ALTER TABLE accounts ADD COLUMN plaid_subtype TEXT;
ALTER TABLE accounts ADD COLUMN answered_plaid TEXT;

-- Accounts saved before Pyggy asked: keep a type that names one choice; ask about the rest.
-- (Mirrors finance_core.models.kind_for_type; a test checks the two agree.) A plain loan or
-- "retirement" doesn't say which kind, and a linked "other" was Pyggy's own guess.
UPDATE accounts SET kind = CASE
    WHEN type = 'brokerage' AND tax_treatment = 'taxable' THEN 'brokerage'
    WHEN type = 'brokerage' AND tax_treatment = 'education' THEN '529'
    WHEN type IN ('brokerage', 'loan', 'retirement') THEN NULL
    WHEN type IN ('other_asset', 'other_liability') AND is_manual = 0 THEN NULL
    ELSE type
END;
UPDATE accounts SET answered_at = created_at WHERE kind IS NOT NULL;
""",
    ),
)

MIGRATIONS += (
    Migration(
        8,
        "every sighting of a home for sale",
        """
-- One row each time a search sees a home: its price, status and days on the market then.
-- listings keeps the latest; this keeps the history (price cuts, time on the market, when a
-- home stopped showing up) for later analysis. Append-only, like balances.
CREATE TABLE listing_history (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id),
    seen_at TEXT NOT NULL,
    price TEXT,
    status TEXT NOT NULL DEFAULT '',
    days_on_market INTEGER,
    hoa_monthly TEXT
);
CREATE INDEX listing_history_listing ON listing_history (listing_id, seen_at);
-- What was known before this table existed: each home as it was last seen.
INSERT INTO listing_history (listing_id, seen_at, price, status, days_on_market, hoa_monthly)
SELECT id, last_seen_at, price, status, days_on_market, hoa_monthly FROM listings;
"""
        + _append_only("listing_history"),
    ),
)

LATEST_VERSION = MIGRATIONS[-1].version


def table_counts(conn: Any) -> dict[str, int]:
    names = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]
    return {n: int(conn.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0]) for n in names}


def current_version(conn: Any) -> int:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version "
        "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    row = conn.execute("SELECT max(version) FROM schema_version").fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def apply_migrations(conn: Any, now_iso: str) -> list[int]:
    """Apply pending migrations, each in its own transaction. Returns the versions applied."""
    have = current_version(conn)
    if have > LATEST_VERSION:
        raise RuntimeError(
            f"database schema v{have} is newer than this app (v{LATEST_VERSION}); update pyggy"
        )
    applied = []
    before = table_counts(conn)
    for mig in MIGRATIONS:
        if mig.version <= have:
            continue
        name = mig.name.replace("'", "''")
        script = (
            f"BEGIN;\n{mig.sql}\n"
            f"INSERT INTO schema_version (version, name, applied_at) "
            f"VALUES ({int(mig.version)}, '{name}', '{now_iso}');\nCOMMIT;"
        )
        try:
            conn.executescript(script)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        applied.append(mig.version)
    if applied:
        after = table_counts(conn)
        lost = [t for t, n in before.items() if t != "schema_version" and after.get(t, 0) < n]
        if lost:
            raise RuntimeError(f"migration lost rows in {', '.join(lost)}; restoring the copy")
    return applied
