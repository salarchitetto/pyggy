"""The two questions for every account: what it is, and whose (canvas "First run and states",
"What each account is, and whose"). The same menus in setup, for a new account, and in
Accounts. Pure: no Qt, no database.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from finance_core.models import (
    LIABILITY_TYPES,
    Account,
    AccountKind,
    AccountType,
    Owner,
    types_for_kind,
)
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.greeting import join_names

K = AccountKind
CHOOSE = "Choose a type"

# The menu, in the canvas's groups and words: (group, ((kind, name, example), ...)).
TYPE_GROUPS: tuple[tuple[str, tuple[tuple[AccountKind, str, str], ...]], ...] = (
    (
        "Everyday money",
        (
            (K.CHECKING, "Checking", "Pay comes in, bills go out"),
            (K.SAVINGS, "Savings", "Money set aside, a money market or a CD"),
            (K.HSA, "Health savings (HSA)", "For medical costs, before tax"),
        ),
    ),
    (
        "Money you owe",
        (
            (K.CREDIT_CARD, "Credit card", "You buy now and pay it later"),
            (K.MORTGAGE, "Mortgage", "The loan on a home"),
            (K.HOME_EQUITY, "Home equity loan", "Borrowed against a home, or a HELOC"),
            (K.CAR_LOAN, "Car loan", "Paid off a bit each month"),
            (K.STUDENT_LOAN, "Student loan", "For school, yours or a child’s"),
            (K.OTHER_LOAN, "Other loan", "A personal loan or payment plan"),
        ),
    ),
    (
        "Investments",
        (
            (K.BROKERAGE, "Brokerage", "Stocks and funds you can sell any time"),
            (K.WORKPLACE, "401(k) or 403(b)", "A retirement plan through work"),
            (K.ROTH_IRA, "Roth IRA", "Retirement money you already paid tax on"),
            (K.TRADITIONAL_IRA, "Traditional IRA", "Retirement money taxed when you take it out"),
            (K.COLLEGE_529, "529 plan", "Savings for school"),
        ),
    ),
    (
        "None of these",
        (
            (K.OTHER_ASSET, "Something else I own", "It adds to your net worth"),
            (K.OTHER_LIABILITY, "Something else I owe", "It takes away from your net worth"),
            (K.UNSURE, "I’m not sure", "Pyggy leaves it out and asks again later"),
        ),
    ),
)
# Only for accounts typed in by hand: a bank never sends these.
TYPED_IN_GROUP: tuple[str, tuple[tuple[AccountKind, str, str], ...]] = (
    "Typed in by hand",
    (
        (K.PROPERTY, "A home or other property", "Its value adds to your net worth"),
        (K.VEHICLE, "A car", "Its value adds to your net worth"),
        (K.RSU, "Shares from work (RSUs)", "Not counted until you turn it on"),
    ),
)

KIND_NAMES: dict[AccountKind, str] = {
    k: name for _g, items in (*TYPE_GROUPS, TYPED_IN_GROUP) for k, name, _d in items
}
# Shorter words for the Accounts table.
SHORT_NAMES: dict[AccountKind, str] = {
    **KIND_NAMES,
    K.HSA: "HSA",
    K.OTHER_ASSET: "Something you own",
    K.OTHER_LIABILITY: "Something you owe",
    K.UNSURE: "Not sure yet",
    K.PROPERTY: "Property",
    K.VEHICLE: "Car",
    K.RSU: "RSUs",
}
OWES = frozenset(k for k in AccountKind if (t := types_for_kind(k)) and t[0] in LIABILITY_TYPES)


def groups(
    typed_in: bool = False,
) -> tuple[tuple[str, tuple[tuple[AccountKind, str, str], ...]], ...]:
    """The menu's groups: typed-in accounts also get home, car and RSUs."""
    return (*TYPE_GROUPS, TYPED_IN_GROUP) if typed_in else TYPE_GROUPS


def kind_name(kind: AccountKind | None) -> str:
    return CHOOSE if kind is None else KIND_NAMES[kind]


def type_label(account: Account) -> str:
    """What the Accounts table says the account is."""
    if account.kind is not None:
        return SHORT_NAMES[account.kind]
    if account.type is AccountType.OTHER_ASSET:
        return CHOOSE
    return {
        AccountType.RETIREMENT: "Retirement (which kind?)",
        AccountType.LOAN: "Loan (which kind?)",
        AccountType.BROKERAGE: "Investments (which kind?)",
        AccountType.OTHER_LIABILITY: "Money owed (which kind?)",
    }.get(account.type, CHOOSE)


def owner_options(profile: Mapping[str, object] | None, two: bool) -> list[tuple[Owner, str]]:
    """ "Whose it is": the people's names, never husband or wife."""
    names = fmt.first_names(profile)
    out = [(Owner.PERSON_1, names[1])]
    if two:
        out.append((Owner.PERSON_2, names[2]))
    out += [(Owner.JOINT, "Joint"), (Owner.SOMEONE_ELSE, "Someone else")]
    return out


@dataclass(frozen=True)
class Choice:
    """One row's answers as they stand on screen."""

    kind: AccountKind | None  # None: "Choose a type"
    owner: Owner
    counted: bool


@dataclass(frozen=True)
class RowIn:
    account: Account
    balance: Decimal | None  # as stored: owed amounts positive
    ask: str  # the line under the name when the type isn't known
    owed_while_unknown: bool  # Plaid says it's owed: counts as owed while they choose
    reason: str = ""  # why Pyggy asks: "new", "unsure", "changed", or "" (nothing to ask)
    joint_copy: str = ""  # "waiting" or "joint": the second link of a joint account

    @property
    def choice(self) -> Choice:
        return Choice(self.account.kind, self.account.owner, self.account.include_in_net_worth)


def needs_lines(rows: Sequence[RowIn]) -> list[tuple[str, str]]:
    """Today's "Needs you" lines for accounts to ask about, in plain words."""
    out: list[tuple[str, str]] = []
    new = [r for r in rows if r.reason == "new"]
    if len(new) > 1:
        waiting = sum(1 for r in new if r.account.kind is None and not r.owed_while_unknown)
        detail = "Say what each one is, and whose."
        if waiting:
            detail += f" {waiting} {'isn’t' if waiting == 1 else 'aren’t'} counted until you do."
        out.append((f"Check {len(new)} new accounts", detail))
    for r in new if len(new) == 1 else ():
        name = r.account.name
        if r.account.kind is None and r.owed_while_unknown:
            out.append((f"Say what kind of loan {name} is", "It counts as money owed until then."))
        elif r.account.kind is None:
            out.append((f"Say what {name} is", "It isn’t counted until you do."))
        else:
            out.append((f"Check a new account: {name}", "Say what it is, and whose."))
    for r in rows:
        if r.reason == "unsure":
            out.append(
                (f"Say what {r.account.name} is", "You weren’t sure, so it isn’t counted yet.")
            )
        elif r.reason == "changed":
            out.append(
                (
                    f"Check what {r.account.name} is",
                    f"{r.account.institution or 'The bank'} calls it something else now. "
                    "Your choice still counts.",
                )
            )
    return out


@dataclass(frozen=True)
class RowView:
    account_id: str
    name: str
    ask: str
    kind: AccountKind | None
    type_text: str
    needs: bool  # no type chosen yet
    owner: Owner
    balance: Decimal | None  # signed for showing: owed negative
    counted: bool
    count_enabled: bool  # off for "Choose a type" and "I'm not sure"


@dataclass(frozen=True)
class CheckView:
    rows: tuple[RowView, ...]  # rows that need a type first
    total: Decimal
    total_label: str  # "Net worth so far" or "Together so far"
    left: int  # how many still need a type
    button: str  # "Looks right" or "Choose 2 more"
    foot: str

    @property
    def ok(self) -> bool:
        return self.left == 0


def signed(kind: AccountKind | None, balance: Decimal, owed_while_unknown: bool) -> Decimal:
    owes = kind in OWES if kind is not None else owed_while_unknown
    return -abs(balance) if owes else balance


def counts(choice: Choice, owed_while_unknown: bool) -> bool:
    if choice.kind is K.UNSURE:
        return False
    if choice.kind is None and not owed_while_unknown:
        return False
    return choice.counted


def build_check(
    rows: Sequence[RowIn],
    choices: Mapping[str, Choice],
    profile: Mapping[str, object] | None,
    two: bool,
) -> CheckView:
    """Setup's "What is each account?" (and the same table for new accounts): rows with no
    type first, the running total, and how many are left to choose."""
    names = fmt.first_names(profile)
    out: list[RowView] = []
    by_owner: dict[Owner, Decimal] = {}
    total = Decimal(0)
    not_known: list[str] = []
    for r in rows:
        c = choices[r.account.id]
        needs = c.kind is None
        bal = r.balance
        shown: Decimal | None = None
        if needs and r.owed_while_unknown:
            shown = None if bal is None else -abs(bal)
        elif c.kind is None or c.kind is K.UNSURE:
            shown = None if bal is None else abs(bal)  # not counted: shown as it stands
            not_known.append(r.account.name)
        elif bal is not None:
            shown = signed(c.kind, bal, False)
        counted = counts(c, r.owed_while_unknown) and not r.joint_copy
        ask = r.ask if needs or c.kind is K.UNSURE else ""
        if r.joint_copy:  # one copy of a joint account counts, never both
            ask = ask or (
                "Not counted until you say whether it’s joint."
                if r.joint_copy == "waiting"
                else "Joint: counted once, from the other link."
            )
        if counted and bal is not None:
            v = signed(c.kind, bal, r.owed_while_unknown)
            total += v
            by_owner[c.owner] = by_owner.get(c.owner, Decimal(0)) + v
        out.append(
            RowView(
                r.account.id,
                r.account.name,
                ask,
                c.kind,
                kind_name(c.kind),
                needs,
                c.owner,
                shown,
                counted,
                c.kind not in (None, K.UNSURE) and not r.joint_copy,
            )
        )
    out.sort(key=lambda v: not v.needs)  # the ones to choose first, as the canvas shows
    left = sum(1 for v in out if v.needs)
    foot = ""
    if two:
        parts = [
            f"{names[1]} {fmt.money(by_owner.get(Owner.PERSON_1, Decimal(0)))}",
            f"{names[2]} {fmt.money(by_owner.get(Owner.PERSON_2, Decimal(0)))}",
        ]
        if by_owner.get(Owner.JOINT):
            parts.append(f"joint {fmt.money(by_owner[Owner.JOINT])}")
        foot = ", ".join(parts) + "."
    if not_known:
        one = len(not_known) == 1
        foot = (foot + " " if foot else "") + (
            f"{join_names(not_known)} {'isn’t' if one else 'aren’t'} counted until Pyggy "
            f"knows what {'it is' if one else 'they are'}."
        )
    return CheckView(
        tuple(out),
        total,
        "Together so far" if two else "Net worth so far",
        left,
        "Looks right" if not left else f"Choose {left} more",
        foot,
    )
