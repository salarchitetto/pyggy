"""Fetch everything for one Plaid Item (one bank login)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from pyggy.connectors.base import ConnectorResult
from pyggy.connectors.plaid import mapping
from pyggy.connectors.plaid.client import PlaidClient, PlaidError
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import TOKEN_PREFIX, SecretStore

MAX_SYNC_RESTARTS = 3
FULL_HISTORY_DAYS = 730
RECENT_DAYS = 45
# For a week after linking, ask for the full investment history on every sync, because Plaid
# may still be loading it in the background (async updates). After that, only recent days.
BACKFILL_WINDOW = timedelta(days=7)
QUIET_INVESTMENT_ERRORS = {
    "NO_INVESTMENT_ACCOUNTS",
    "PRODUCTS_NOT_SUPPORTED",
    "PRODUCT_NOT_ENABLED",
    "INVALID_PRODUCT",
    "NO_INVESTMENT_AUTH_ACCOUNTS",
}


class MissingTokenError(RuntimeError):
    pass


def token_name(connection_id: str) -> str:
    return TOKEN_PREFIX + connection_id


class PlaidConnector:
    name = "plaid"

    def __init__(
        self,
        client_factory: Callable[[str | None], PlaidClient],
        secrets: SecretStore,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        full_investment_history: bool = False,
    ) -> None:
        """``client_factory(environment)`` returns a client with the right keys.
        ``full_investment_history`` re-pulls 24 months of investment activity once, e.g. to
        fill in the detail (contribution, match, reinvested dividend) older versions dropped."""
        self.client_factory = client_factory
        self.secrets = secrets
        self.now = now
        self.full_investment_history = full_investment_history

    def fetch(self, connection: Connection) -> ConnectorResult:
        token = self.secrets.get(token_name(connection.id))
        if not token:
            raise MissingTokenError(
                f"No access token for {connection.institution}. Reconnect this bank."
            )
        fetched_at = self.now()
        warnings: list[str] = []
        with self.client_factory(connection.environment) as client:
            accounts_resp = client.get_accounts(token)
            records, balances, warns = mapping.map_accounts(
                accounts_resp.get("accounts", []), connection.institution, fetched_at
            )
            warnings += warns

            added, modified, removed, cursor, status = self._sync_transactions(
                client, token, connection.sync_cursor
            )
            if status and status != "HISTORICAL_UPDATE_COMPLETE":
                warnings.append(
                    f"{connection.institution}: Plaid is still loading transaction history. "
                    "More will appear on the next sync."
                )

            has_investments = any(r.account.is_investment for r in records)
            securities: list[dict[str, Any]] = []
            holdings: list[dict[str, Any]] = []
            inv_txns: list[dict[str, Any]] = []
            if has_investments:
                try:
                    h = client.get_holdings(token)
                    holdings, securities = h.get("holdings", []), h.get("securities", [])
                    inv, inv_secs = self._investment_transactions(client, token, connection)
                    inv_txns = inv
                    securities += inv_secs
                except PlaidError as exc:
                    if exc.error_code == "PRODUCT_NOT_READY":
                        warnings.append(
                            f"{connection.institution}: investment data is still loading at "
                            "Plaid. It will appear on a later sync."
                        )
                    elif exc.error_code not in QUIET_INVESTMENT_ERRORS:
                        raise

        transactions = [mapping.map_transaction(t) for t in added + modified]
        unique_secs = {s["security_id"]: s for s in securities}
        return ConnectorResult(
            connection=replace(connection, sync_cursor=cursor, status="ok"),
            fetched_at=fetched_at,
            accounts=tuple(records),
            balances=tuple(balances),
            transactions=tuple(transactions),
            removed_transaction_ids=tuple(f"plaid-{r['transaction_id']}" for r in removed),
            securities=tuple(mapping.map_securities(list(unique_secs.values()))),
            holdings=tuple(mapping.map_holdings(holdings, fetched_at)),
            investment_transactions=tuple(mapping.map_investment_transactions(inv_txns)),
            warnings=tuple(warnings),
            history=str(status or ""),
        )

    @staticmethod
    def _sync_transactions(
        client: PlaidClient, token: str, start_cursor: str | None
    ) -> tuple[
        list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str | None, str | None
    ]:
        """Page through /transactions/sync. If the data changes mid-way, start over."""
        for _attempt in range(MAX_SYNC_RESTARTS):
            added: list[dict[str, Any]] = []
            modified: list[dict[str, Any]] = []
            removed: list[dict[str, Any]] = []
            cursor = start_cursor
            status: str | None = None
            try:
                while True:
                    page = client.sync_transactions(token, cursor)
                    added += page.get("added", [])
                    modified += page.get("modified", [])
                    removed += page.get("removed", [])
                    cursor = page.get("next_cursor", cursor)
                    status = page.get("transactions_update_status", status)
                    if not page.get("has_more"):
                        return added, modified, removed, cursor, status
            except PlaidError as exc:
                if exc.error_code != "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION":
                    raise
        raise PlaidError(
            0,
            "API_ERROR",
            "SYNC_RESTART_LIMIT",
            "transactions kept changing during sync; try again later",
        )

    def _investment_transactions(
        self, client: PlaidClient, token: str, connection: Connection
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        today = self.now().date()
        created = connection.created_at
        backfill = (
            created is None
            or self.now() - created < BACKFILL_WINDOW
            or self.full_investment_history
        )
        days = FULL_HISTORY_DAYS if backfill or connection.last_synced_at is None else RECENT_DAYS
        start = (today - timedelta(days=days)).isoformat()
        items: list[dict[str, Any]] = []
        securities: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = client.get_investment_transactions(token, start, today.isoformat(), offset)
            batch = page.get("investment_transactions", [])
            items += batch
            securities += page.get("securities", [])
            offset += len(batch)
            if not batch or offset >= int(page.get("total_investment_transactions", 0)):
                return items, securities
