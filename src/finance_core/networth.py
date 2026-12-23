"""Net worth from balance snapshots.

Each account counts **once**, at its latest balance on or before the requested time. An
investment account's balance already includes its cash and its holdings, so holdings are
never added on top. RSUs, and any account the user excludes, are reported separately and
left out of the total.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal

from finance_core.models import Account, BalanceSnapshot, Provenance, TaxTreatment

ZERO = Decimal(0)
STALE_AFTER = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class NetWorthLine:
    account: Account
    snapshot: BalanceSnapshot

    @property
    def signed_value(self) -> Decimal:
        """Contribution to net worth: assets +, liabilities - (once, whatever the sign)."""
        if self.account.is_liability:
            return -abs(self.snapshot.current)
        return self.snapshot.current


@dataclass(frozen=True, slots=True)
class NetWorth:
    total: Decimal
    assets: Decimal
    liabilities: Decimal  # positive number: total owed
    lines: tuple[NetWorthLine, ...]
    excluded: tuple[NetWorthLine, ...]  # e.g. RSUs, shown but not counted
    missing: tuple[Account, ...]  # accounts with no balance yet
    by_tax_treatment: Mapping[TaxTreatment, Decimal]
    provenance: Provenance


def latest_snapshots(
    snapshots: Iterable[BalanceSnapshot], at: datetime
) -> dict[str, BalanceSnapshot]:
    """Each account's newest snapshot taken at or before ``at``."""
    latest: dict[str, BalanceSnapshot] = {}
    for snap in snapshots:
        if snap.as_of > at:
            continue
        current = latest.get(snap.account_id)
        if current is None or snap.as_of > current.as_of:
            latest[snap.account_id] = snap
    return latest


def net_worth(
    accounts: Iterable[Account], snapshots: Iterable[BalanceSnapshot], at: datetime
) -> NetWorth:
    latest = latest_snapshots(snapshots, at)
    lines: list[NetWorthLine] = []
    excluded: list[NetWorthLine] = []
    missing: list[Account] = []
    for account in accounts:
        if account.archived:
            continue
        snap = latest.get(account.id)
        if snap is None:
            missing.append(account)
            continue
        (lines if account.include_in_net_worth else excluded).append(NetWorthLine(account, snap))

    assets = sum((ln.snapshot.current for ln in lines if not ln.account.is_liability), ZERO)
    # Money owed is taken away once, whatever sign the bank sends it with.
    liabilities = sum((abs(ln.snapshot.current) for ln in lines if ln.account.is_liability), ZERO)
    by_tax: dict[TaxTreatment, Decimal] = defaultdict(lambda: ZERO)
    for ln in lines:
        if not ln.account.is_liability:
            by_tax[ln.account.tax_treatment] += ln.snapshot.current

    oldest = min((ln.snapshot.as_of for ln in lines), default=at)
    notes = []
    stale = [ln.account.name for ln in lines if at - ln.snapshot.as_of > STALE_AFTER]
    if stale:
        notes.append("Balances older than 7 days: " + ", ".join(sorted(stale)))
    if missing:
        notes.append("No balance yet: " + ", ".join(sorted(a.name for a in missing)))
    manual = any(ln.account.is_manual for ln in lines)
    return NetWorth(
        total=assets - liabilities,
        assets=assets,
        liabilities=liabilities,
        lines=tuple(lines),
        excluded=tuple(excluded),
        missing=tuple(missing),
        by_tax_treatment=dict(by_tax),
        provenance=Provenance(
            as_of=oldest,
            is_estimate=manual,
            assumptions=("Manually entered values are your own estimates.",) if manual else (),
            notes=tuple(notes),
        ),
    )


def net_worth_series(
    accounts: Sequence[Account], snapshots: Sequence[BalanceSnapshot], times: Iterable[datetime]
) -> list[tuple[datetime, Decimal]]:
    """Net worth at each requested time, from the snapshot history."""
    return [(t, net_worth(accounts, snapshots, t).total) for t in times]


def owed_as_positive(
    accounts: Mapping[str, Account], snapshots: Iterable[BalanceSnapshot]
) -> list[BalanceSnapshot]:
    """Balances with every amount owed made positive (some banks send it negative), so it
    is taken away once everywhere, from the account's type alone."""
    out = []
    for snap in snapshots:
        account = accounts.get(snap.account_id)
        if account is not None and account.is_liability and snap.current < 0:
            snap = replace(snap, current=-snap.current)
        out.append(snap)
    return out


def accounts_by_id(accounts: Iterable[Account]) -> Mapping[str, Account]:
    return {a.id: a for a in accounts}
