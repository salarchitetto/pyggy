"""One refresh: optionally sync every bank, then rebuild the screen data."""

from __future__ import annotations

from dataclasses import dataclass, field

from pyggy.context import AppContext
from pyggy.services import plaid
from pyggy.storage.db import utcnow
from pyggy.storage.repos import accounts as account_repo
from pyggy.viewmodels.snapshot import AppSnapshot, build_app_snapshot


@dataclass(frozen=True)
class RefreshResult:
    snapshot: AppSnapshot
    outcomes: tuple[plaid.SyncOutcome, ...] = field(default_factory=tuple)
    synced: bool = False
    market_notes: tuple[str, ...] = ()

    def summary(self) -> str:
        if not self.synced:
            return ""
        if not self.outcomes:
            return "No banks linked yet."
        ok = sum(1 for o in self.outcomes if o.error is None)
        parts = [f"Synced {ok} of {len(self.outcomes)} bank(s)"]
        reauth = [o.connection.institution for o in self.outcomes if o.needs_reauth]
        failed = [o.connection.institution for o in self.outcomes if o.error and not o.needs_reauth]
        if reauth:
            parts.append("needs reconnecting: " + ", ".join(reauth))
        if failed:
            parts.append("failed: " + ", ".join(failed))
        return "; ".join(parts) + "."

    def warnings(self) -> list[str]:
        result: list[str] = list(self.market_notes)
        for o in self.outcomes:
            if o.summary:
                result += list(o.summary.warnings)
        return result


def run_refresh(
    ctx: AppContext,
    *,
    sync: bool,
    make_client: plaid.ClientFactory | None = None,
) -> RefreshResult:
    outcomes: list[plaid.SyncOutcome] = []
    with ctx.open_db() as db:
        has_banks = any(c.connector == "plaid" for c in account_repo.list_connections(db))
        do_sync = sync and not ctx.is_demo and has_banks
        if do_sync:
            outcomes = plaid.sync_all(
                db, ctx.secrets, make_client or plaid.default_client_factory()
            )
        snapshot = build_app_snapshot(db, utcnow(), ctx.mode)
    return RefreshResult(snapshot, tuple(outcomes), do_sync)
