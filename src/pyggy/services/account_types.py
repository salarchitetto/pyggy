"""What each account is, and whose (canvas "First run and states").

Every account needs two answers: what it is (its kind, one choice from the menu) and whose
it is. Pyggy fills in the kind only when the bank sends a specific subtype that means exactly
one choice (``connectors.plaid.mapping.PLAID_KINDS``); otherwise the menu says "Choose a type".

- A new account is asked about, wherever it came from: setup, a bank already linked, a
  typed-in account, a file import.
- "I'm not sure" is an answer: the account is left out of every total and listed in Needs you.
- Until someone knows what an account is, it isn't counted, except money Plaid says is owed
  (a loan or credit), which still counts as owed while they choose which kind.
- The owner starts as whose the bank is: the one owner its other accounts share (set on
  Connections with "Whose"), else the person whose keys linked it. "Someone else" (a parent's or a
  child's account) isn't counted unless they turn it on.
- The person's answer always wins: a sync never changes it. If the bank later calls the
  account something else, Pyggy asks instead of changing it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from finance_core.models import (
    Account,
    AccountKind,
    AccountType,
    Owner,
    TaxTreatment,
    types_for_kind,
)
from pyggy.connectors.plaid import mapping
from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos.accounts import TypeState

NEW, UNSURE, CHANGED = "new", "unsure", "changed"
# Left-out reasons (the same map as joint copies: account id -> why it isn't counted).
NO_TYPE, SOMEONE_ELSE = "type", "someone_else"


def known_side(account: Account) -> bool:
    """Whether Pyggy can count an account at all: it has an answer, or (with none yet) it's
    known to be owed, or it already had a definite type before Pyggy asked."""
    if account.kind is AccountKind.UNSURE:
        return False
    if account.kind is not None:
        return True
    return account.type is not AccountType.OTHER_ASSET  # the placeholder for "nobody knows"


def not_counted(accounts: Iterable[Account]) -> dict[str, str]:
    """Accounts left out of every total: no type yet or "I'm not sure", and someone else's
    accounts they haven't turned on."""
    out: dict[str, str] = {}
    for a in accounts:
        if a.archived:
            continue
        if not known_side(a):
            out[a.id] = NO_TYPE
        elif a.owner is Owner.SOMEONE_ELSE and not a.include_in_net_worth:
            out[a.id] = SOMEONE_ELSE
    return out


@dataclass(frozen=True)
class Question:
    """One account Pyggy needs to ask about."""

    account: Account
    reason: str  # NEW, UNSURE or CHANGED
    ask: str  # the short line under the name ("What kind of loan is it?"), or ""
    now_called: str  # CHANGED: what the bank calls it now ("savings"), else ""


def signature(state: TypeState | None) -> str | None:
    return mapping.plaid_signature(state.plaid_type, state.plaid_subtype) if state else None


def ask_line(account: Account, state: TypeState | None) -> str:
    """Why the menu is empty, in the canvas's words ("" when Pyggy filled it in)."""
    if account.kind is not None and account.kind is not AccountKind.UNSURE:
        return ""
    if account.kind is AccountKind.UNSURE:
        return "You weren’t sure. It isn’t counted until you choose."
    if state is None or not (state.plaid_type or state.plaid_subtype):
        return "What is this account?"
    return mapping.ask_line(state.plaid_type, state.plaid_subtype, account.institution)


def question_for(account: Account, state: TypeState | None) -> Question | None:
    if account.archived:
        return None
    sig = signature(state)
    if state is not None and state.answered_at is None:
        return Question(account, NEW, ask_line(account, state), "")
    if account.kind is AccountKind.UNSURE:
        return Question(account, UNSURE, ask_line(account, state), "")
    if state is not None and sig is not None and state.answered_plaid != sig:
        bank = account.institution or "The bank"
        called = " ".join((state.plaid_subtype or "").lower().split())
        if not called or called == "other":
            line = f"{bank} doesn’t say what this is now. Check your choice is right."
        elif state.answered_plaid is None:  # answered before Pyggy kept what Plaid said
            line = f"{bank} calls it “{called}”. Check your choice is right."
        else:
            line = f"{bank} now calls it “{called}”. Your choice stays until you change it."
        return Question(account, CHANGED, line, called)
    return None


def questions(db: Database) -> list[Question]:
    """Every account to ask about, ones that aren't counted first."""
    states = account_repo.type_states(db)
    out = [
        q
        for a in account_repo.list_accounts(db)
        if (q := question_for(a, states.get(a.id))) is not None
    ]
    out.sort(key=lambda q: (known_side(q.account), q.account.name.lower()))
    return out


def answer(
    db: Database,
    account_id: str,
    kind: AccountKind,
    owner: Owner,
    counted: bool | None = None,
) -> Account:
    """Save the person's two answers. ``counted`` None: count it, except someone else's.

    A workplace plan that was a Roth 401(k) stays Roth when they keep "401(k) or 403(b)".
    """
    account = account_repo.get_account(db, account_id)
    if account is None:
        raise KeyError(account_id)
    roth = (
        account.kind is kind is AccountKind.WORKPLACE and account.tax_treatment is TaxTreatment.ROTH
    )
    types = types_for_kind(kind, roth=roth)
    # "I'm not sure": keep how it was counted so nothing else moves; it's left out anyway.
    account_type, tax = types if types else (account.type, account.tax_treatment)
    if counted is None:
        counted = owner is not Owner.SOMEONE_ELSE and account.include_in_net_worth
    state = account_repo.type_states(db).get(account_id)
    account_repo.save_answer(
        db, account_id, kind, account_type, tax, owner, counted, signature(state)
    )
    return account_repo.get_account(db, account_id) or account


BANK_OWNERS = (Owner.PERSON_1, Owner.PERSON_2, Owner.JOINT)


def bank_owner(owners: Iterable[Owner]) -> Owner | None:
    """Whose a bank is: the one owner its accounts share, leaving someone else's aside.
    None when they differ ("Mixed") or there are none yet."""
    seen = {o for o in owners if o is not Owner.SOMEONE_ELSE}
    return seen.pop() if len(seen) == 1 else None


def set_bank_owner(db: Database, connection_id: str, owner: Owner) -> int:
    """Connections' "Whose": every account at one bank sign-in becomes ``owner``'s, except
    ones marked someone else's (a parent's or a child's), which stay out of the totals.
    New accounts there follow it (``bank_owner``). Returns how many accounts changed."""
    if owner not in BANK_OWNERS:
        raise ValueError("a bank belongs to person 1, person 2, or both")
    changed = 0
    with db.transaction():
        for account_id, now in account_repo.owners_at(db, connection_id):
            if now is Owner.SOMEONE_ELSE or now is owner:
                continue
            account_repo.set_owner(db, account_id, owner.value)
            changed += 1
    return changed


def answer_all(db: Database, answers: Mapping[str, tuple[AccountKind, Owner, bool]]) -> None:
    """Setup's "Looks right": every account's answers at once."""
    with db.transaction():
        for account_id, (kind, owner, counted) in answers.items():
            answer(db, account_id, kind, owner, counted)


def check_after_sync(db: Database, account_ids: Iterable[str]) -> None:
    """After a sync: an account answered before Pyggy knew what Plaid calls it (saved before
    this version) is checked once. If Plaid's subtype means the same choice, nothing to ask;
    otherwise it's asked about, and the old answer stays until they choose."""
    states = account_repo.type_states(db)
    for account_id in account_ids:
        state = states.get(account_id)
        if state is None or state.answered_at is None or state.answered_plaid is not None:
            continue
        sig = signature(state)
        if sig is None:
            continue
        account = account_repo.get_account(db, account_id)
        if account is not None and account.kind is mapping.suggest_kind(
            state.plaid_type, state.plaid_subtype
        ):
            account_repo.set_answered_plaid(db, account_id, sig)
