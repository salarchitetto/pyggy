"""Classification and the no-double-counting rules (decision 25)."""

from datetime import date
from decimal import Decimal

import pytest

from finance_core.dates import Month
from finance_core.ledger.classify import classify
from finance_core.ledger.pending import split_pending
from finance_core.ledger.real_spending import monthly_spending
from finance_core.ledger.rules import Direction, Rule
from finance_core.ledger.transfers import match_transfers
from finance_core.models import KindSource, TxnKind

from .conftest import txn

D = date(2026, 3, 10)


def kinds(result):
    return {t.id: t.kind for t in result.posted}


# --- pending -----------------------------------------------------------------


def test_posted_replaces_pending_even_if_amount_changed():
    p = txn("card", D, "-40.00", "Diner", id="p1", pending=True)
    posted = txn("card", D, "-48.00", "Diner", id="x1", pending_transaction_id="p1")
    still = txn("card", D, "-12.00", "Cafe", id="p2", pending=True)
    split = split_pending([p, posted, still])
    assert [t.id for t in split.posted] == ["x1"]
    assert [t.id for t in split.pending] == ["p2"]
    assert [t.id for t in split.superseded] == ["p1"]


def test_pending_never_counts_as_spending(accounts):
    result = classify(
        [
            txn("card", D, "-48.00", id="x1", category="Food"),
            txn("card", D, "-12.00", id="p2", pending=True, category="Food"),
        ],
        accounts,
    )
    spend = monthly_spending(result.posted + result.pending, accounts)
    assert spend[Month(2026, 3)].gross == Decimal("48.00")


# --- card payments and transfers -------------------------------------------


def test_card_payment_and_purchases_counted_once(accounts):
    purchases = [
        txn("card", D, "-300.00", category="Groceries"),
        txn("card", D, "-200.00", category="Dining"),
    ]
    pay_out = txn("chk", date(2026, 3, 20), "-500.00", "CARD AUTOPAY", id="po")
    pay_in = txn("card", date(2026, 3, 21), "500.00", "PAYMENT THANK YOU", id="pi")
    result = classify([*purchases, pay_out, pay_in], accounts)
    k = kinds(result)
    assert k["po"] is k["pi"] is TxnKind.CARD_PAYMENT
    assert monthly_spending(result.posted, accounts)[Month(2026, 3)].gross == Decimal("500.00")


def test_transfer_window_and_closest_date(accounts):
    out = txn("chk", date(2026, 3, 1), "-100.00", id="o")
    far = txn("sav", date(2026, 3, 9), "100.00", id="far")
    near = txn("sav", date(2026, 3, 2), "100.00", id="near")
    pairs = match_transfers([out, far, near], accounts)
    assert [(p.outflow.id, p.inflow.id) for p in pairs] == [("o", "near")]
    assert pairs[0].outflow_kind is TxnKind.INTERNAL_TRANSFER


def test_each_side_joins_one_pair_only(accounts):
    a = txn("chk", D, "-50.00", id="a")
    b = txn("chk", D, "-50.00", id="b")
    c = txn("sav", D, "50.00", id="c")
    pairs = match_transfers([a, b, c], accounts)
    assert len(pairs) == 1


def test_same_account_never_pairs(accounts):
    assert match_transfers([txn("chk", D, "-5"), txn("chk", D, "5")], accounts) == []


def test_contribution_and_loan_kinds(accounts):
    result = classify(
        [
            txn("chk", D, "-1000", id="c1"),
            txn("brk", D, "1000", id="c2"),
            txn("chk", D, "-2100", id="m1"),
            txn("mort", D, "2100", id="m2"),
        ],
        accounts,
    )
    k = kinds(result)
    assert k["c1"] is k["c2"] is TxnKind.INVESTMENT_CONTRIBUTION
    assert k["m1"] is TxnKind.LOAN_PAYMENT and k["m2"] is TxnKind.INTERNAL_TRANSFER
    spend = monthly_spending(result.posted, accounts)[Month(2026, 3)]
    assert spend.gross == Decimal("2100")  # loan payment counts once, investing not at all


def test_trades_inside_brokerage_are_never_spending(accounts):
    result = classify(
        [
            txn("brk", D, "-950.00", "BUY VTI", id="buy"),
            txn("brk", D, "400.00", "SELL BND", id="sell"),
        ],
        accounts,
    )
    assert set(kinds(result).values()) == {TxnKind.INTERNAL_TRANSFER}
    assert result.review == ()
    assert monthly_spending(result.posted, accounts) == {}


def test_unmatched_card_payment_goes_to_review(accounts):
    result = classify(
        [txn("chk", D, "-75", provider_category="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", id="u")],
        accounts,
    )
    assert kinds(result)["u"] is TxnKind.CARD_PAYMENT
    assert result.review[0].transaction_id == "u"


# --- precedence --------------------------------------------------------------


def test_user_tag_beats_rule_beats_match(accounts):
    user = txn("chk", D, "-500", id="u", kind=TxnKind.SPENDING, kind_source=KindSource.USER)
    other_side = txn("sav", D, "500", id="s")
    ruled = txn("chk", D, "1300", "ZELLE FROM RILEY", id="r")
    rule = Rule(
        "r1",
        kind=TxnKind.PARTNER_RENT_SHARE,
        description_contains="zelle from riley",
        direction=Direction.IN,
    )
    result = classify([user, other_side, ruled], accounts, [rule])
    k = kinds(result)
    assert k["u"] is TxnKind.SPENDING  # user tag kept; not paired with the savings deposit
    assert k["r"] is TxnKind.PARTNER_RENT_SHARE
    assert next(t for t in result.posted if t.id == "r").kind_source is KindSource.RULE


def test_rule_validation_and_matching():
    with pytest.raises(ValueError):
        Rule("x", description_contains="a")  # no kind or category
    with pytest.raises(ValueError):
        Rule("x", kind=TxnKind.SPENDING)  # no condition
    rule = Rule(
        "x",
        category="Coffee",
        merchant_contains="bean",
        min_amount=Decimal(2),
        max_amount=Decimal(10),
        direction=Direction.OUT,
    )
    assert rule.matches(txn("chk", D, "-4.50", merchant="Blue Bean Co"))
    assert not rule.matches(txn("chk", D, "-40", merchant="Blue Bean Co"))
    assert not rule.matches(txn("chk", D, "4.50", merchant="Blue Bean Co"))


def test_rule_priority():
    from finance_core.ledger.rules import first_match

    low = Rule("low", category="A", description_contains="x")
    high = Rule("high", category="B", description_contains="x", priority=5)
    assert first_match([low, high], txn("chk", D, "-1", "x")).id == "high"


# --- review prompts ----------------------------------------------------------


def test_unexplained_inflow_and_checks_need_review(accounts):
    result = classify(
        [
            txn("chk", D, "60", "VENMO CASHOUT", id="v"),
            txn("chk", D, "-3200", "CHECK 1043", id="ck", check_number="1043"),
            txn("chk", D, "4100", "ACME PAYROLL", id="pay", provider_category="INCOME_WAGES"),
        ],
        accounts,
    )
    reviewed = {r.transaction_id for r in result.review}
    assert reviewed == {"ck"}
    assert kinds(result)["pay"] is TxnKind.INCOME
    # Money in through Venmo is someone paying you back, and counts without asking.
    assert kinds(result)["v"] is TxnKind.FRIEND_REPAYMENT


def test_what_the_bank_already_names_is_not_asked_about(accounts):
    """Investing the bank names, ATM cash, app payments to people and fee refunds count
    without a question; a plain transfer out to someone still asks."""
    out = "TRANSFER_OUT_"
    result = classify(
        [
            txn(
                "chk",
                D,
                "-500",
                "BROKER X",
                id="inv",
                provider_category=out + "INVESTMENT_AND_RETIREMENT_FUNDS",
            ),
            txn("chk", D, "-100", "ATM 123", id="atm", provider_category=out + "WITHDRAWAL"),
            txn(
                "chk",
                D,
                "-40",
                "APP PAYMENT",
                id="app",
                provider_category=out + "TRANSFER_OUT_FROM_APPS",
            ),
            txn("chk", D, "3", "ATM FEE REFUND", id="fee", provider_category="BANK_FEES_ATM_FEES"),
            txn(
                "chk",
                D,
                "-900",
                "ONLINE TRANSFER",
                id="ask",
                provider_category=out + "OTHER_TRANSFER_OUT",
            ),
        ],
        accounts,
    )
    assert {r.transaction_id for r in result.review} == {"ask"}
    k = kinds(result)
    assert k["inv"] is TxnKind.INVESTMENT_CONTRIBUTION and k["fee"] is TxnKind.REFUND
    assert k["atm"] is TxnKind.SPENDING and k["app"] is TxnKind.SPENDING


def test_a_regular_monthly_transfer_out_counts_as_investing(accounts):
    """A 2,500 'dump' each month to a broker Pyggy doesn't know by name is investing; a monthly
    check (usually rent), two months, or amounts all over the place are not."""
    from datetime import date as day

    out = "TRANSFER_OUT_OTHER_TRANSFER_OUT"
    rows = []
    for m in (1, 2, 3, 4):
        rows.append(
            txn(
                "chk",
                day(2026, m, 3),
                "-2500",
                f"WEB XFER TO NORTHPEAK {m}0{m}",
                id=f"np{m}",
                provider_category=out,
            )
        )
        rows.append(
            txn(
                "chk",
                day(2026, m, 1),
                "-2900",
                f"CHECK 10{m}",
                id=f"ck{m}",
                check_number=f"10{m}",
                provider_category=out,
            )
        )
        rows.append(
            txn(
                "chk",
                day(2026, m, 9),
                f"-{300 + 97 * m}",
                "WEB XFER TO MISC",
                id=f"mx{m}",
                provider_category=out,
            )
        )
    for m in (1, 2):
        rows.append(
            txn(
                "chk",
                day(2026, m, 5),
                "-800",
                "WEB XFER TO TWICE",
                id=f"tw{m}",
                provider_category=out,
            )
        )
    k = kinds(classify(rows, accounts))
    assert all(k[f"np{m}"] is TxnKind.INVESTMENT_CONTRIBUTION for m in (1, 2, 3, 4))
    assert not any(k[f"ck{m}"] is TxnKind.INVESTMENT_CONTRIBUTION for m in (1, 2, 3, 4))
    assert not any(k[f"mx{m}"] is TxnKind.INVESTMENT_CONTRIBUTION for m in (1, 2, 3, 4))
    assert k["tw1"] is not TxnKind.INVESTMENT_CONTRIBUTION


def test_money_sent_to_a_broker_by_name_is_investing(accounts):
    for name in ("FIDELITY MONEYLINE", "SCHWAB BROKERAGE", "WEBULL FUND", "Interactive Brokers"):
        k = kinds(classify([txn("chk", D, "-1000", name, id="b")], accounts))
        assert k["b"] is TxnKind.INVESTMENT_CONTRIBUTION, name


# --- real spending -----------------------------------------------------------


def _tag(t, kind):
    from dataclasses import replace

    return replace(t, kind=kind, kind_source=KindSource.USER)


def test_real_spending_rules(accounts):
    march, april = date(2026, 3, 5), date(2026, 4, 5)
    data = [
        txn("chk", march, "-3200", "RENT", category="Rent"),
        txn("card", march, "-400", category="Dining"),
        _tag(txn("chk", march, "100", "VENMO"), TxnKind.FRIEND_REPAYMENT),
        _tag(txn("chk", march, "1280", "ZELLE"), TxnKind.PARTNER_RENT_SHARE),
        # April: rent paid by check, tagged; partner share applies
        _tag(txn("chk", april, "-3200", "CHECK 1050", check_number="1050"), TxnKind.RENT_BY_CHECK),
        _tag(txn("chk", april, "1280", "ZELLE"), TxnKind.PARTNER_RENT_SHARE),
        # May: no rent from our accounts, so the partner's share is NOT subtracted
        _tag(txn("chk", date(2026, 5, 5), "1280", "ZELLE"), TxnKind.PARTNER_RENT_SHARE),
        txn("card", date(2026, 5, 9), "-90", category="Dining"),
        txn("card", date(2026, 5, 12), "30", "REFUND", category="Dining"),
    ]
    result = classify(data, accounts)
    spend = monthly_spending(result.posted, accounts)
    mar, apr, may = spend[Month(2026, 3)], spend[Month(2026, 4)], spend[Month(2026, 5)]
    assert mar.by_category == {"Dining": Decimal(400), "Rent": Decimal(3200)}
    assert mar.gross == Decimal(3600)
    assert mar.real == Decimal(3600 - 100 - 1280)
    assert apr.by_category == {"Rent": Decimal(3200)}
    assert apr.real == Decimal(3200 - 1280)
    assert may.partner_rent_share_received == Decimal(1280)
    assert may.partner_rent_share_applied == 0
    assert may.real == Decimal(60)


def test_partner_share_capped_at_rent(accounts):
    data = [
        txn("chk", D, "-1000", category="Rent"),
        _tag(txn("chk", D, "2500"), TxnKind.PARTNER_RENT_SHARE),
    ]
    m = monthly_spending(classify(data, accounts).posted, accounts)[Month(2026, 3)]
    assert m.partner_rent_share_applied == Decimal(1000)
    assert m.real == 0


def test_money_to_a_brokerage_is_investing_not_spending(accounts):
    result = classify(
        [
            txn(
                "chk",
                D,
                "-500",
                "VANGUARD BUY INVESTMENT",
                id="van",
                provider_category="TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS",
            ),
            txn("chk", D, "-250", "FIDELITY TRANSFER", id="fid"),
        ],
        accounts,
    )
    assert kinds(result)["van"] is TxnKind.INVESTMENT_CONTRIBUTION
    assert kinds(result)["fid"] is TxnKind.INVESTMENT_CONTRIBUTION


def test_plaid_transfer_codes_have_names():
    from pyggy.connectors.plaid.mapping import category_from_code

    assert category_from_code("TRANSFER_OUT_TRANSFER_OUT_FROM_APPS") == "Sent to people"
    assert category_from_code("TRANSFER_OUT_WITHDRAWAL") == "Cash"
    assert category_from_code("TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS") == ""
    assert category_from_code("FOOD_AND_DRINK_GROCERIES") == "Groceries"
