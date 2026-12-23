"""Savings goals: saved, target, monthly amount, finish date and whether it's on track."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from finance_core.retirement import month_to_date

ZERO = Decimal(0)


@dataclass(frozen=True)
class Goal:
    id: str
    name: str
    saved: Decimal
    target: Decimal | None  # None: no amount chosen yet (e.g. a college goal from setup)
    monthly: Decimal
    target_date: date | None = None
    whose: int | None = None  # person 1 or 2; None: both

    @property
    def done(self) -> bool:
        return self.target is not None and self.saved >= self.target

    def months_left(self) -> int | None:
        if self.done:
            return 0
        if self.target is None or self.monthly <= 0:
            return None
        left = self.target - self.saved
        return int(-(-left // self.monthly))

    def finish(self, today: date) -> date | None:
        months = self.months_left()
        return None if months is None else month_to_date(today, months)

    def on_track(self, today: date) -> bool:
        if self.done or self.target_date is None or self.target is None:
            return True
        finish = self.finish(today)
        return finish is not None and finish <= self.target_date

    def needed_monthly(self, today: date) -> Decimal | None:
        """Monthly amount that would finish by the target date."""
        if self.target_date is None or self.done or self.target is None:
            return None
        months = (self.target_date.year - today.year) * 12 + self.target_date.month - today.month
        return (self.target - self.saved) / max(1, months)


def summary(goals: Sequence[Goal], today: date, money: Callable[[Decimal], str]) -> str:
    """Goals summary template (canvas note "sgo")."""
    if not goals:
        return "No goals yet. Add one, like an emergency fund, a trip or a down payment."
    done = [g for g in goals if g.done]
    others = [g for g in goals if not g.done]
    on = [g for g in others if g.on_track(today)]
    verb = "is" if len(done) == 1 else "are"
    first = (
        f"{len(done)} of your {len(goals)} goals {verb} done, and {len(on)} of the others "
        f"{'is' if len(on) == 1 else 'are'} on track."
    )
    behind = [g for g in others if not g.on_track(today)]
    if behind:
        g = behind[0]
        need = (g.needed_monthly(today) or ZERO) - g.monthly
        d = g.target_date or today
        return f"{first} {g.name} needs {money(need)} more a month to finish by {d:%b %Y}."
    nxt = min(
        (g for g in others if g.finish(today)),
        key=lambda g: g.finish(today) or date.max,
        default=None,
    )
    if nxt is not None:
        f = nxt.finish(today) or today
        return f"{first} The next to finish is {nxt.name}, in {f:%b %Y}, est."
    return first
