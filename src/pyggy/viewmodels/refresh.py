"""One refresh: optionally sync every bank, then rebuild the screen data."""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from pyggy.context import AppContext
from pyggy.services import history, market_data, plaid
from pyggy.services import people as people_service
from pyggy.storage.db import utcnow
from pyggy.storage.repos import accounts as account_repo
from pyggy.viewmodels.snapshot import AppSnapshot, build_app_snapshot


@dataclass(frozen=True)
class RefreshResult:
    snapshot: AppSnapshot
    outcomes: tuple[plaid.SyncOutcome, ...] = field(default_factory=tuple)
    synced: bool = False
    market_notes: tuple[str, ...] = ()
    by_person: dict[int, AppSnapshot] = field(default_factory=dict)  # two people: each view
    names: dict[int, str] = field(default_factory=dict)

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
    market_transport: httpx.BaseTransport | None = None,
) -> RefreshResult:
    """Sync banks, then free market data (Tiingo prices, FRED rate), then recalculate.

    RentCast is never called here: it is metered, so it only runs on an explicit request.
    """
    outcomes: list[plaid.SyncOutcome] = []
    notes: list[str] = []
    with ctx.open_db() as db:
        has_banks = any(c.connector == "plaid" for c in account_repo.list_connections(db))
        do_sync = sync and not ctx.is_demo and has_banks
        if do_sync:
            outcomes = plaid.sync_all(
                db, ctx.secrets, make_client or plaid.default_client_factory()
            )
        if sync and not ctx.is_demo:
            for update in (
                market_data.update_prices,
                market_data.update_mortgage_rate,
                market_data.update_market_indexes,
            ):
                try:
                    notes += update(db, ctx.secrets, market_transport).warnings
                except Exception as exc:  # market data must never break a refresh
                    notes.append(f"Market data update failed: {exc}")
        if sync and not ctx.is_demo:
            history.record_daily(db)  # once a day; a day without a sync stays a gap
        now = utcnow()
        snapshot = build_app_snapshot(db, now, ctx.mode)
        by_person: dict[int, AppSnapshot] = {}
        names: dict[int, str] = {}
        if people_service.two_people_view(db):
            for person in people_service.people(db):
                names[person.number] = person.label()
                by_person[person.number] = build_app_snapshot(db, now, ctx.mode, person.number)
    return RefreshResult(
        snapshot, tuple(outcomes), do_sync, tuple(notes), by_person=by_person, names=names
    )
