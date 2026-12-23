"""Load the demo household into a database.

Demo mode always uses its own throwaway database (see ``pyggy.context.open_demo_context``),
regenerated at each launch, so it can never mix with, or overwrite, real data.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from pyggy.connectors.housing import ListingRecord
from pyggy.demo.household import (
    LISTINGS,
    TOWNS,
    DemoHousehold,
    build_demo,
    demo_price_history,
    example_properties,
)
from pyggy.services import housing
from pyggy.services.sync import store_result
from pyggy.storage.db import Database, connect
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import ledger, planning, snapshots


def load_demo(db: Database, end: date | None = None) -> DemoHousehold:
    end_day = end or datetime.now(UTC).date()
    demo = build_demo(end_day)
    store_result(db, demo.result, "demo")
    with db.transaction():
        for account, snaps in demo.manual_accounts:
            account_repo.upsert_account(db, account, keep_user_fields=False)
            snapshots.append_balances(db, snaps)
        for config_id, config in demo.payroll.items():
            planning.save_payroll(db, config_id, config, "Example Corp")
        for rule in demo.rules:
            ledger.save_rule(db, rule)
        for override in demo.overrides:
            ledger.set_override(db, override)
        planning.set_setting(db, "profile", demo.profile)
        planning.set_setting(db, "towns", TOWNS)
        planning.set_setting(db, "properties", example_properties(end_day))
        closes, dividends = demo_price_history(end_day)
        for sec_id, rows in closes.items():
            snapshots.record_prices(db, sec_id, rows, "demo")
        for sec_id, rows in dividends.items():
            snapshots.record_dividends(db, sec_id, rows, "demo")
        planning.set_setting(
            db,
            "goals",
            [
                {
                    "id": "emergency",
                    "name": "Emergency fund",
                    "saved": "18000",
                    "target": "25000",
                    "monthly": "600",
                    "date": "2027-12-01",
                },
                {
                    "id": "trip",
                    "name": "Trip to Lisbon",
                    "saved": "1800",
                    "target": "4500",
                    "monthly": "500",
                    "date": "2027-06-01",
                },
                {
                    "id": "down",
                    "name": "Home down payment",
                    "saved": "8000",
                    "target": "45000",
                    "monthly": "400",
                    "date": "2029-06-01",
                },
                {
                    "id": "car",
                    "name": "Car repair buffer",
                    "saved": "1500",
                    "target": "1500",
                    "monthly": "0",
                },
            ],
        )
        planning.set_setting(
            db, "home", {"price": "385000", "down_pct": "0.10", "monthly_limit": "3300"}
        )
        # The assistant is on in the sample household, so its tab can be explored. No model is
        # chosen: it opens on "Where should the assistant run?" (still local only).
        planning.set_setting(
            db,
            "assistant",
            {"enabled": True, "provider": "builtin", "model": "", "keep_chats": "until quit"},
        )
        housing.upsert_listings(
            db,
            [
                ListingRecord(
                    f"demo-{i}",
                    address,
                    town,
                    "NJ",
                    "",
                    Decimal(price),
                    Decimal(beds),
                    Decimal(baths),
                    sqft,
                    None,
                    None,
                    "Single Family",
                    None,
                    "Active",
                    None,
                    days,
                )
                for i, (address, town, price, beds, baths, sqft, days) in enumerate(LISTINGS)
            ],
            "demo",
            demo.result.fetched_at,
        )
    planning.save_networth_import(db, "demo-networth-history.csv", demo.networth_history)
    return demo


def open_demo_database(end: date | None = None) -> Database:
    db = connect(":memory:", new_key())
    load_demo(db, end)
    return db
