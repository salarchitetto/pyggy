"""A fake Plaid API (fictional data) served through httpx.MockTransport."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

import httpx

ACCOUNTS = [
    {
        "account_id": "chk1",
        "name": "Plaid Checking",
        "mask": "0000",
        "type": "depository",
        "subtype": "checking",
        "balances": {"current": 1100.5, "available": 1000.5, "iso_currency_code": "USD"},
    },
    {
        "account_id": "cc1",
        "name": "Plaid Credit Card",
        "mask": "3333",
        "type": "credit",
        "subtype": "credit card",
        "balances": {"current": 410.25, "iso_currency_code": "USD"},
    },
    {
        "account_id": "ira1",
        "name": "Plaid Roth IRA",
        "mask": "5555",
        "type": "investment",
        "subtype": "roth",
        "balances": {"current": 25000.0, "iso_currency_code": "USD"},
    },
]


def txn(tid: str, account: str, amount: float, date: str, name: str, **kw: Any) -> dict:
    return {
        "transaction_id": tid,
        "account_id": account,
        "amount": amount,
        "date": date,
        "name": name,
        "pending": False,
        "pending_transaction_id": None,
        **kw,
    }


class FakePlaid:
    def __init__(self) -> None:
        self.calls: dict[str, int] = defaultdict(int)
        self.bodies: dict[str, list[dict]] = defaultdict(list)
        self.errors: dict[str, list[dict]] = defaultdict(list)  # path -> queued error bodies
        self.sync_pages = [
            {
                "added": [
                    txn(
                        "t1",
                        "chk1",
                        4.5,
                        "2026-12-01",
                        "Coffee",
                        personal_finance_category={
                            "primary": "FOOD_AND_DRINK",
                            "detailed": "FOOD_AND_DRINK_COFFEE",
                        },
                    )
                ],
                "modified": [],
                "removed": [],
                "next_cursor": "c1",
                "has_more": True,
                "transactions_update_status": "INITIAL_UPDATE_COMPLETE",
            },
            {
                "added": [
                    txn(
                        "t2",
                        "chk1",
                        -2500,
                        "2026-12-15",
                        "ACME PAYROLL",
                        personal_finance_category={"primary": "INCOME", "detailed": "INCOME_WAGES"},
                    ),
                    txn("t3", "cc1", 60, "2026-12-16", "Grocer", pending=True),
                ],
                "modified": [],
                "removed": [{"transaction_id": "t0"}],
                "next_cursor": "c2",
                "has_more": False,
                "transactions_update_status": "HISTORICAL_UPDATE_COMPLETE",
            },
        ]
        self.link_sessions: list[dict] = []
        self.holdings_error: dict | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content or b"{}")
        self.calls[path] += 1
        self.bodies[path].append(body)
        if self.errors[path]:
            return httpx.Response(400, json=self.errors[path].pop(0))
        route = getattr(self, "r_" + path.strip("/").replace("/", "_"), None)
        if route is None:
            return httpx.Response(404, json={"error_code": "NOT_FOUND", "error_message": path})
        return httpx.Response(200, json=route(body))

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    # routes
    def r_link_token_create(self, body):
        return {
            "link_token": "link-sandbox-abc",
            "hosted_link_url": "https://hosted.plaid.test/x",
            "expiration": "2026-12-22T00:00:00Z",
        }

    def r_link_token_get(self, body):
        return {"link_token": body["link_token"], "link_sessions": self.link_sessions}

    def r_item_public_token_exchange(self, body):
        return {
            "access_token": "access-sandbox-fake",
            "item_id": "item123",
        }  # pyggy: allow-secret-scan

    def r_sandbox_public_token_create(self, body):
        return {"public_token": "public-sandbox-fake"}

    def r_accounts_get(self, body):
        return {"accounts": ACCOUNTS, "item": {"item_id": "item123"}}

    def r_transactions_sync(self, body):
        index = {None: 0, "c1": 1}.get(body.get("cursor"), 1)
        return self.sync_pages[index]

    def r_investments_holdings_get(self, body):
        return {
            "holdings": [
                {
                    "account_id": "ira1",
                    "security_id": "s1",
                    "quantity": 50.5,
                    "institution_price": 300.1,
                    "institution_price_as_of": "2026-12-18",
                    "cost_basis": 12000.0,
                }
            ],
            "securities": [
                {
                    "security_id": "s1",
                    "ticker_symbol": "TOT",
                    "name": "Total Fund",
                    "type": "etf",
                    "is_cash_equivalent": False,
                }
            ],
        }

    def r_investments_transactions_get(self, body):
        offset = body["options"]["offset"]
        items = [
            {
                "investment_transaction_id": f"i{n}",
                "account_id": "ira1",
                "security_id": "s1",
                "date": "2026-11-0" + str(n + 1),
                "name": "BUY TOT",
                "quantity": 1,
                "amount": 300.0,
                "price": 300.0,
                "type": "buy",
            }
            for n in range(3)
        ]
        return {
            "investment_transactions": items[offset : offset + 2],
            "total_investment_transactions": 3,
            "securities": [],
        }
