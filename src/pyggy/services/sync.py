"""Store a connector's result: one database transaction per sync, logged in ``sync_runs``."""

from __future__ import annotations

from dataclasses import dataclass, replace

from finance_core.models import Owner
from pyggy.connectors.base import Connector, ConnectorResult
from pyggy.services import account_types
from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import ledger, planning, snapshots
from pyggy.storage.repos.accounts import Connection


@dataclass(frozen=True, slots=True)
class SyncSummary:
    connection_id: str
    accounts: int
    balances_added: int
    transactions: int
    removed: int
    holdings_added: int
    warnings: tuple[str, ...]


def store_result(db: Database, result: ConnectorResult, source: str) -> SyncSummary:
    with db.transaction():
        conn = replace(result.connection, last_synced_at=result.fetched_at)
        account_repo.upsert_connection(db, conn)
        # New accounts: whose the bank is (Connections' "Whose"), else whose keys linked it.
        # Accounts already stored keep the owner the person chose.
        whose = account_types.bank_owner(o for _id, o in account_repo.owners_at(db, conn.id))
        for rec in result.accounts:
            account = rec.account
            if whose is not None and account.owner is Owner.PERSON_1:
                account = replace(account, owner=whose)
            elif conn.person == 2 and account.owner is Owner.PERSON_1:
                account = replace(account, owner=Owner.PERSON_2)
            account_repo.upsert_account(
                db,
                account,
                connection_id=conn.id,
                external_id=rec.external_id,
                mask=rec.mask,
                plaid_type=rec.plaid_type,
                plaid_subtype=rec.plaid_subtype,
                stated=rec.stated,
            )
        account_types.check_after_sync(db, [rec.account.id for rec in result.accounts])
        balances = snapshots.append_balances(db, result.balances)
        count = ledger.upsert_transactions(db, result.transactions, source)
        ledger.mark_removed(db, result.removed_transaction_ids)
        snapshots.upsert_securities(db, result.securities)
        holdings = snapshots.append_holdings(db, result.holdings, source)
        snapshots.upsert_investment_transactions(db, result.investment_transactions, source)
    return SyncSummary(
        conn.id,
        len(result.accounts),
        balances,
        count,
        len(result.removed_transaction_ids),
        holdings,
        result.warnings,
    )


def sync(db: Database, connector: Connector, connection: Connection) -> SyncSummary:
    """Fetch and store, recording the run. Errors are logged and then re-raised."""
    run = planning.start_sync_run(db, connector.name, connection.id)
    try:
        result = connector.fetch(connection)
        summary = store_result(db, result, connector.name)
    except Exception as exc:
        planning.finish_sync_run(db, run, "error", f"{type(exc).__name__}: {exc}")
        raise
    planning.finish_sync_run(
        db, run, "ok", f"{summary.transactions} transactions, {summary.balances_added} balances"
    )
    return summary
