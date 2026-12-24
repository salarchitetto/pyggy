"""The setup questions, as data (canvas "Questions"): Short is 9, Full is 19.

Each question has an id, a page, a type, a default, follow-ups that appear only when they
apply, and a note on what it changes. Setup and Settings > Redo the interview use the same
list. Every question can be skipped; answers are saved after each page. Fields start blank
(the mockup's names, amounts and towns are sample data), except "How should Pyggy talk to
you?", which starts at Politely.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

Answers = Mapping[str, Any]

PAGES = (
    (
        "you",
        "Tell Pyggy who it’s for",
        "Skip anything you’d rather not answer. Pyggy uses a sensible default and tells you.",
    ),
    (
        "partner",
        "About your partner",
        "Their pay is never added to yours. It’s used for the split, Buy a home, Retirement "
        "and taxes when you file together.",
    ),
    ("kids", "Your children", "Ages only. Pyggy never asks for their names."),
    ("pay", "What comes in", ""),
    (
        "home",
        "Where you live",
        "This decides which home tabs you see. You can change it later in Settings.",
    ),
    (
        "goals",
        "What you’re working toward",
        "Pyggy sets up a goal for each one. You choose the amounts later.",
    ),
    ("later", "When work is optional", "Rough guesses are fine. These set your “enough”."),
    ("yours", "Make it yours", "All of this can be changed in Settings."),
)

STATES = (
    "Alabama",
    "Alaska",
    "Arizona",
    "Arkansas",
    "California",
    "Colorado",
    "Connecticut",
    "Delaware",
    "District of Columbia",
    "Florida",
    "Georgia",
    "Hawaii",
    "Idaho",
    "Illinois",
    "Indiana",
    "Iowa",
    "Kansas",
    "Kentucky",
    "Louisiana",
    "Maine",
    "Maryland",
    "Massachusetts",
    "Michigan",
    "Minnesota",
    "Mississippi",
    "Missouri",
    "Montana",
    "Nebraska",
    "Nevada",
    "New Hampshire",
    "New Jersey",
    "New Mexico",
    "New York",
    "North Carolina",
    "North Dakota",
    "Ohio",
    "Oklahoma",
    "Oregon",
    "Pennsylvania",
    "Rhode Island",
    "South Carolina",
    "South Dakota",
    "Tennessee",
    "Texas",
    "Utah",
    "Vermont",
    "Virginia",
    "Washington",
    "West Virginia",
    "Wisconsin",
    "Wyoming",
    "Outside the US",
)
_CODES = [
    "AL",
    "AK",
    "AZ",
    "AR",
    "CA",
    "CO",
    "CT",
    "DE",
    "DC",
    "FL",
    "GA",
    "HI",
    "ID",
    "IL",
    "IN",
    "IA",
    "KS",
    "KY",
    "LA",
    "ME",
    "MD",
    "MA",
    "MI",
    "MN",
    "MS",
    "MO",
    "MT",
    "NE",
    "NV",
    "NH",
    "NJ",
    "NM",
    "NY",
    "NC",
    "ND",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VT",
    "VA",
    "WA",
    "WV",
    "WI",
    "WY",
]
STATE_CODES = dict(zip(STATES[:-1], _CODES, strict=True))

RENT, OWN_HOME, RENTAL, BUYING = (
    "No, I rent",
    "The home I live in",
    "A rental or second home",
    "I’m thinking of buying",
)
EXCLUSIVE = {RENT: OWN_HOME, OWN_HOME: RENT}  # can't both be selected


@dataclass(frozen=True)
class Question:
    id: str
    page: str
    kind: str  # choice, multi, number, names, ages, kid_ages, state, list_towns,
    #            list_addresses, theme
    title: str
    help: str = ""
    options: tuple[str, ...] = ()
    short: bool = False  # one of the 9 essentials
    default: Any = None
    pre: str = ""  # e.g. "$"
    post: str = ""  # e.g. "a month"
    changes: str = ""  # what the answer changes (shown in Settings and the side panel)
    parent: str = ""  # a follow-up of this question
    when: Callable[[Answers], bool] | None = None  # follow-ups: shown only when this is true
    followups: tuple[str, ...] = field(default_factory=tuple)

    def applies(self, answers: Answers) -> bool:
        return self.when is None or bool(self.when(answers))


def _has_kids(a: Answers) -> bool:
    return a.get("kids") == "Yes"


QUESTIONS: tuple[Question, ...] = (
    # -- You -----------------------------------------------------------------------------
    Question(
        "who",
        "you",
        "choice",
        "Who are you planning for?",
        "Decides whether budgets and goals are for one person or shared.",
        ("Just me", "Me and a partner", "Something else"),
        short=True,
        changes="Shared or single budget.",
    ),
    Question(
        "names",
        "you",
        "names",
        "What should Pyggy call you?",
        "Used in the morning greeting.",
        changes="The greeting on Today.",
    ),
    Question(
        "kids",
        "you",
        "choice",
        "Do you have children?",
        "Childcare, college and a bigger safety cushion can all change your plan.",
        ("No", "Yes", "Planning to"),
        short=True,
        changes="Their own page, shown only after Yes. Ages only, never names. Adds a Kids "
        "budget category, childcare and college. Planning to: a What if on Retirement.",
    ),
    # -- Children (their own page, only after "Yes") --------------------------------------
    Question(
        "kid_ages",
        "kids",
        "kid_ages",
        "How old are they?",
        "Ages only. Pyggy never asks for their names.",
        short=True,
        when=_has_kids,
        changes="Retirement and goals use each child’s age.",
    ),
    Question(
        "childcare",
        "kids",
        "number",
        "What do you pay for childcare?",
        pre="$",
        post="a month, for all of them",
        short=True,
        when=_has_kids,
        changes="Counts as a cost now, and drops out of later years when it ends.",
    ),
    Question(
        "college",
        "kids",
        "choice",
        "Would you like to help pay for college?",
        options=("No", "Some of it", "Half", "All of it"),
        short=True,
        when=_has_kids,
        followups=("college_yearly", "has_529", "balance_529", "invested_529"),
        changes="One goal per child. Retirement takes the yearly amount out in the years each "
        "child is 18 to 21, using the 529 first.",
    ),
    Question(
        "college_yearly",
        "kids",
        "number",
        "About how much a year, for each child?",
        "Your share, in today’s dollars. Leave it blank to decide later.",
        pre="$",
        post="a year, for 4 years",
        parent="college",
        when=lambda a: _has_kids(a) and a.get("college") not in (None, "No"),
    ),
    Question(
        "has_529",
        "kids",
        "choice",
        "Do you have a 529 plan?",
        "A savings account for education. Growth isn’t taxed when it’s spent on school costs.",
        ("Yes", "No", "Not sure"),
        parent="college",
        when=lambda a: _has_kids(a) and a.get("college") not in (None, "No"),
    ),
    Question(
        "balance_529",
        "kids",
        "number",
        "How much is in it, and added each month?",
        pre="$",
        post="in it now",
        parent="college",
        when=lambda a: (
            _has_kids(a) and a.get("college") not in (None, "No") and a.get("has_529") == "Yes"
        ),
    ),
    Question(
        "invested_529",
        "kids",
        "choice",
        "Is that money invested?",
        options=("Yes", "No, it’s in cash", "Not sure"),
        parent="college",
        when=lambda a: (
            _has_kids(a) and a.get("college") not in (None, "No") and a.get("has_529") == "Yes"
        ),
    ),
    Question(
        "age",
        "you",
        "ages",
        "How old are you?",
        "Retirement uses the older age.",
        short=True,
        post="years",
        changes="Retirement and When to quit. Uses the older.",
    ),
    Question(
        "state",
        "you",
        "state",
        "Which state do you live in?",
        "For state tax on investments, and for comparing other places.",
        STATES,
        changes="State tax on gains.",
    ),
    # -- Partner (its own page, only after "Me and a partner") ----------------------------
    Question(
        "partner_pay",
        "partner",
        "pair",
        "What does your partner bring home, and earn before tax?",
        "Never added to your own income. Leave out anything you don’t know.",
        short=True,
        when=lambda a: a.get("who") in ("Me and a partner", "Something else"),
        changes="The split, the share of both incomes on Buy a home, Retirement, and tax "
        "when you file together.",
    ),
    Question(
        "partner_k401",
        "partner",
        "pair",
        "Their 401(k): how much each paycheck, and the match?",
        "Worked out from their accounts when Pyggy can see them. Anything it can’t see is "
        "left blank, never zero.",
        when=lambda a: (
            a.get("who") in ("Me and a partner", "Something else") and bool(a.get("two_linked"))
        ),
        changes="Counted as investing for them on every tab.",
    ),
    Question(
        "split",
        "partner",
        "choice",
        "How do you split costs?",
        "If you pool everything, money between you is a transfer, and Pyggy never asks about it.",
        ("Half each", "By income", "We pool everything", "Something else"),
        short=True,
        when=lambda a: a.get("who") in ("Me and a partner", "Something else"),
        changes="Your share on Buy a home; pooling turns money between you into transfers.",
    ),
    # -- Pay -----------------------------------------------------------------------------
    Question(
        "pay",
        "pay",
        "number",
        "Is this your usual take-home pay?",
        "What reaches your bank each month, for the household.",
        short=True,
        pre="$",
        post="a month",
        changes="What counts as a large purchase (5%), share of pay.",
    ),
    Question(
        "steady",
        "pay",
        "choice",
        "Is it about the same every month?",
        "If it changes, Pyggy budgets from a lower month so you’re not caught short.",
        ("About the same", "Goes up and down", "I’m paid now and then"),
        changes="If it varies, budgets use the lowest of the last 6 months.",
    ),
    Question(
        "pay_gross",
        "pay",
        "number",
        "What’s your pay before tax?",
        "Yours alone. With your filing status, it sets the tax rate on RSUs and gains.",
        pre="$",
        post="a year",
        changes="The tax rate on RSUs and gains.",
    ),
    Question(
        "filing",
        "pay",
        "choice",
        "How do you file taxes?",
        "Brackets come from the IRS table for the year, with its date.",
        ("Single", "Married, filing jointly", "Married, filing separately", "Head of household"),
        changes="The tax rate on RSUs and gains.",
    ),
    Question(
        "match",
        "pay",
        "choice",
        "Do you put money in a 401(k) or similar plan at work?",
        "Your amount and your employer’s match both count as investing everywhere.",
        ("Yes", "No", "Not sure", "I work for myself"),
        followups=("k401",),
        changes="Both count as investing on every tab; the match is shown separately. A "
        "suggestion when you’re not getting all of the match.",
    ),
    Question(
        "k401",
        "pay",
        "pair",
        "What share of each paycheck goes to your 401(k), and what’s the match?",
        "It’s on your pay stub or benefits page, e.g. 10% with a match of 4%.",
        parent="match",
        when=lambda a: a.get("match") == "Yes",
    ),
    # -- Home ----------------------------------------------------------------------------
    Question(
        "own",
        "home",
        "multi",
        "Do you own any property?",
        "Pick all that fit. Homes, rentals and land all count.",
        (RENT, OWN_HOME, RENTAL, BUYING),
        short=True,
        followups=("addresses", "towns", "max_monthly"),
        changes="Property tab, Buy a home tab.",
    ),
    Question(
        "addresses",
        "home",
        "list_addresses",
        "What are the addresses?",
        "Optional. Add as many as you own. Each is sent to RentCast to estimate its value "
        "only after you add it. RentCast asks for a card even for its free plan; Pyggy stays "
        "under its free 50 requests a month, so you’re never charged.",
        parent="own",
        when=lambda a: bool(set(a.get("own") or []) & {OWN_HOME, RENTAL}),
    ),
    Question(
        "towns",
        "home",
        "list_towns",
        "Which towns are you looking in?",
        "Type a town and press Enter, pick a suggestion, or paste a list with commas.",
        parent="own",
        when=lambda a: BUYING in (a.get("own") or []),
    ),
    Question(
        "max_monthly",
        "home",
        "number",
        "What’s the most you’d pay a month?",
        pre="$",
        post="a month, all costs in",
        parent="own",
        when=lambda a: BUYING in (a.get("own") or []),
    ),
    Question(
        "housing",
        "home",
        "number",
        "What do you pay for housing?",
        "Rent, or your whole house payment.",
        short=True,
        pre="$",
        post="a month",
        changes="Compared on Buy a home.",
    ),
    # -- Goals ---------------------------------------------------------------------------
    Question(
        "emergency",
        "goals",
        "choice",
        "How much would you keep for emergencies?",
        "This money stays out of your other plans.",
        ("1 month", "3 months", "6 months", "12 months"),
        short=True,
        changes="Kept out of goal and home plans.",
    ),
    Question(
        "saving",
        "goals",
        "multi",
        "What are you saving for?",
        "Pick as many as you like.",
        ("A home", "Retirement", "A trip", "Paying off debt", "College", "A car"),
        short=True,
        changes="One goal each.",
    ),
    Question(
        "debts",
        "goals",
        "multi",
        "Do you owe anything Pyggy can’t see?",
        "Anything not in the accounts you linked, so your net worth is right.",
        (
            "Student loans",
            "Medical bills",
            "Money owed to family",
            "Something else",
            "Nothing else",
        ),
        followups=("debt_total",),
        changes="A typed-in account.",
    ),
    Question(
        "debt_total",
        "goals",
        "number",
        "About how much in all?",
        pre="$",
        post="You can add rates and payments in Accounts.",
        parent="debts",
        when=lambda a: bool(set(a.get("debts") or []) - {"Nothing else"}),
    ),
    # -- Later ---------------------------------------------------------------------------
    Question(
        "retired_spending",
        "later",
        "number",
        "What would you spend a year when retired?",
        "In today’s money. This starts from what you spend now.",
        short=True,
        pre="$",
        post="a year",
        changes="“Enough” is 25 times it.",
    ),
    Question(
        "stop_age",
        "later",
        "number",
        "When would you like to stop working?",
        "Pyggy compares this with your real pace.",
        post="years old",
        changes="The target line on Retirement and When to quit.",
    ),
    Question(
        "abroad",
        "later",
        "choice",
        "Would you ever live in another country?",
        "When to quit can show places where your money would last sooner.",
        ("Show me", "No, leave it out"),
        changes="Shows or hides that list.",
    ),
    # -- Yours ---------------------------------------------------------------------------
    Question(
        "talk",
        "yours",
        "choice",
        "How should Pyggy talk to you?",
        "Only on When to quit. Everything else stays plain.",
        ("Politely", "A little swearing"),
        default="Politely",
        changes="Wording on When to quit.",
    ),
    Question(
        "weekly",
        "yours",
        "choice",
        "Want a weekly check-in?",
        "A short summary of the week when you open Pyggy.",
        ("Sunday evening", "Monday morning", "No thanks"),
        changes="Settings.",
    ),
    Question(
        "theme",
        "yours",
        "theme",
        "Pick a look",
        "Each theme has light and dark.",
        changes="Settings.",
    ),
)
BY_ID = {q.id: q for q in QUESTIONS}


def main_questions(full: bool, answers: Answers | None = None) -> list[Question]:
    """The 9 (Short) or 21 (Full) top-level questions, in page order. A partner adds their
    page (2 more) and children theirs (3 more), only once those answers say so."""
    return [
        q
        for q in QUESTIONS
        if not q.parent
        and (full or q.short)
        and (q.when is None or (answers is not None and q.applies(answers)))
    ]


def page_questions(page: str, answers: Answers, full: bool) -> list[Question]:
    """A page's questions, with any follow-ups that apply right after their parent."""
    out: list[Question] = []
    for q in main_questions(full, answers):
        if q.page != page:
            continue
        out.append(q)
        out.extend(BY_ID[f] for f in q.followups if BY_ID[f].applies(answers))
    return out


def pages_for(full: bool, answers: Answers | None = None) -> list[tuple[str, str, str]]:
    return [p for p in PAGES if any(q.page == p[0] for q in main_questions(full, answers))]


def toggle_multi(question: Question, current: Sequence[str], option: str) -> list[str]:
    """Select/unselect an option, honouring "No, I rent" vs "The home I live in" and
    "Nothing else" (which clears the others)."""
    chosen = list(current)
    if option in chosen:
        return [c for c in chosen if c != option]
    if question.id == "own" and option in EXCLUSIVE:
        chosen = [c for c in chosen if c != EXCLUSIVE[option]]
    if question.id == "debts":
        chosen = [] if option == "Nothing else" else [c for c in chosen if c != "Nothing else"]
    return [*chosen, option]


def defaults_from_accounts(take_home: Any, spending: Any, linked: bool) -> dict[str, str]:
    """Prefill pay and retired spending only when accounts are linked (never claim it was
    worked out otherwise)."""
    if not linked:
        return {}
    out: dict[str, str] = {}
    if take_home:
        out["pay"] = f"{take_home:,.0f}"
    if spending:
        out["retired_spending"] = f"{spending * 12:,.0f}"
    return out


# -- applying the answers ---------------------------------------------------------------


@dataclass
class Applied:
    profile: dict[str, Any]
    goals: list[dict[str, Any]]
    towns: list[dict[str, str]] | None = None  # the shared "towns to watch" list
    addresses: list[str] = field(default_factory=list)  # new properties to add
    debt_total: str | None = None  # a typed-in "Other debts" account
    prefs: dict[str, Any] = field(default_factory=dict)  # app settings, not personal data


def _num(v: Any) -> str | None:
    text = str(v or "").replace(",", "").replace("$", "").replace("%", "").strip()
    try:
        float(text)
    except ValueError:
        return None
    return text


def kid_age_now(kid: Mapping[str, Any], today: Any) -> int:
    """Ages are saved with the date they were given, so they go up over time."""
    from datetime import date

    try:
        then = date.fromisoformat(str(kid.get("as_of")))
    except ValueError:
        return int(kid.get("age") or 0)
    years = today.year - then.year - ((today.month, today.day) < (then.month, then.day))
    return int(kid.get("age") or 0) + max(0, years)


def childcare_end_default(ages: Sequence[int], today: Any) -> str | None:
    """Around when the youngest starts school (turns 5), in September. Editable later."""
    young = [a for a in ages if a < 5]
    if not young:
        return None
    return f"{today.year + 5 - min(young)}-09-01"


COLLEGE_SHARE = {"Some of it": "some", "Half": "half", "All of it": "all"}


def apply_answers(
    answers: Answers, today: Any, profile: Mapping[str, Any], goals: Sequence[Mapping[str, Any]]
) -> Applied:
    """Fold answers into the profile and goals. Skipped questions change nothing."""
    p = dict(profile)
    out = [dict(g) for g in goals]
    ids = {g.get("id") for g in out}
    res = Applied(p, out)
    a = answers
    if a.get("who"):
        p["household"] = a["who"]
        if a["who"] == "Just me":
            p["partner"] = None
        elif not p.get("partner"):
            p["partner"] = {"name": ""}
    names = a.get("names") or []
    if names:
        if names[0]:
            p["name"] = str(names[0]).strip()
        if len(names) > 1 and names[1] and isinstance(p.get("partner"), dict):
            p["partner"] = {**p["partner"], "name": str(names[1]).strip()}
    if a.get("kids"):
        p["has_kids"] = a["kids"]
        if a["kids"] != "Yes":
            p["kids"] = []
    if a.get("kids") == "Yes":
        ages = [int(x) for x in (a.get("kid_ages") or []) if str(x).strip() != ""]
        p["kids"] = [{"age": age, "as_of": today.isoformat()} for age in ages]
        care = _num(a.get("childcare"))
        if care is not None:
            p["childcare"] = {
                "monthly": care,
                "ends": (p.get("childcare") or {}).get("ends")
                or childcare_end_default(ages, today),
            }
        share = COLLEGE_SHARE.get(str(a.get("college") or ""))
        yearly = _num(a.get("college_yearly"))
        if share:
            p["college_share"] = share
            for i, age in enumerate(ages):
                gid = f"college-{i + 1}"
                start = today.year + max(0, 18 - age)
                if gid not in ids:
                    out.append(
                        {
                            "id": gid,
                            "name": f"College, child {i + 1}",
                            "saved": "0",
                            "target": str(float(yearly) * 4) if yearly else "",
                            "yearly": yearly or "",
                            "monthly": "0",
                            "date": f"{start}-09-01",
                            "kind": "college",
                            "share": share,
                        }
                    )
                    ids.add(gid)
                elif yearly:
                    for g in out:
                        if g.get("id") == gid:
                            g["yearly"], g["target"] = yearly, str(float(yearly) * 4)
        if a.get("has_529"):
            plan = {"has": a["has_529"]}
            if a["has_529"] == "Yes":
                b = a.get("balance_529") or {}
                plan.update(
                    {
                        "balance": _num(b.get("balance")) or "0",
                        "monthly": _num(b.get("monthly")) or "0",
                        "invested": a.get("invested_529") or "Not sure",
                    }
                )
            p["plan_529"] = plan
    ages = [int(x) for x in (a.get("age") or []) if str(x).strip() != ""]
    if ages:
        p["birth_year"] = today.year - max(ages)  # retirement uses the older age
    if a.get("state"):
        p["state"] = STATE_CODES.get(a["state"], "") if a["state"] != "Outside the US" else ""
    if _num(a.get("pay")):
        p["take_home_month"] = _num(a.get("pay"))
    if a.get("steady"):
        p["pay_steady"] = a["steady"]
    if a.get("match"):
        k = a.get("k401") or {}
        p["match"] = {
            "answer": a["match"],
            "pct": _num(k.get("match_pct")),
            "pct_of_pay": _num(k.get("pct_of_pay")),
            "per_paycheck": _num(k.get("per_paycheck")),  # older answers: dollars
        }
    if _num(a.get("pay_gross")):
        p["gross_income"] = _num(a.get("pay_gross"))  # yours alone: never the partner's
    if a.get("filing"):
        p["filing_status"] = a["filing"]
    if a.get("who") in ("Me and a partner", "Something else"):
        partner = dict(p.get("partner") or {})
        pay = a.get("partner_pay") or {}
        if _num(pay.get("take_home")):
            partner["take_home_month"] = _num(pay.get("take_home"))
        if _num(pay.get("gross")):
            partner["gross_income"] = _num(pay.get("gross"))
        k = a.get("partner_k401") or {}
        if _num(k.get("pct_of_pay")) or _num(k.get("per_paycheck")) or _num(k.get("match_pct")):
            partner["k401"] = {
                "pct_of_pay": _num(k.get("pct_of_pay")),
                "per_paycheck": _num(k.get("per_paycheck")),
                "match_pct": _num(k.get("match_pct")),
            }
        if a.get("split"):
            partner["split"] = a["split"]
            partner["pooled"] = a["split"] == "We pool everything"
        p["partner"] = partner
    own = a.get("own")
    if own is not None:
        chosen = set(own)
        p["homes"] = {"property": bool(chosen & {OWN_HOME, RENTAL}), "buy": BUYING in chosen}
        res.addresses = [str(x).strip() for x in (a.get("addresses") or []) if str(x).strip()]
        if a.get("towns") is not None:
            res.towns = list(a.get("towns") or [])
        if _num(a.get("max_monthly")):
            p["home_max_monthly"] = _num(a.get("max_monthly"))
    if _num(a.get("housing")):
        p["housing_month"] = _num(a.get("housing"))
    if a.get("emergency"):
        p["emergency_months"] = int(str(a["emergency"]).split()[0])
        if "emergency" not in ids:
            out.append(
                {
                    "id": "emergency",
                    "name": "Emergency fund",
                    "saved": "0",
                    "target": "",
                    "monthly": "0",
                }
            )
            ids.add("emergency")
    names_for = {
        "A home": ("down-payment", "Down payment"),
        "A trip": ("trip", "Trip"),
        "Paying off debt": ("debt", "Pay off debt"),
        "College": ("college", "College"),
        "A car": ("car", "Car"),
    }
    for pick in a.get("saving") or []:
        if pick in names_for and names_for[pick][0] not in ids:
            gid, name = names_for[pick]
            out.append({"id": gid, "name": name, "saved": "0", "target": "", "monthly": "0"})
            ids.add(gid)
    if _num(a.get("debt_total")):
        res.debt_total = _num(a.get("debt_total"))
    if _num(a.get("retired_spending")):
        p["retirement_spending_goal"] = _num(a.get("retired_spending"))
    if _num(a.get("stop_age")):
        p["retire_at_age"] = int(float(_num(a.get("stop_age")) or 0))
    if a.get("abroad"):
        p["show_abroad"] = a["abroad"] == "Show me"
    if a.get("talk"):
        res.prefs["quit_polite"] = a["talk"] == "Politely"
    if a.get("weekly"):
        res.prefs["weekly_checkin"] = a["weekly"]
    if a.get("theme"):
        res.prefs["theme"] = a["theme"]
    p["answers"] = {k: v for k, v in a.items() if k not in ("names",)}
    return res


# -- hints under the questions (canvas wording) -------------------------------------------

RENTCAST_MONTHLY_CAP = 40  # Pyggy's own cap per 31 days (RentCast's free plan is 50)


def _money(v: float) -> str:
    return f"${v:,.0f}"


def hint(qid: str, a: Answers, today: Any) -> str:
    def num(key: str) -> float:
        n = _num(a.get(key))
        return float(n) if n else 0.0

    pay = num("pay")
    if qid == "pay":
        return (
            f"A purchase of {_money(pay * 0.05)} or more would count as large for you."
            if pay
            else "Enter an amount, or skip and Pyggy will work it out as paychecks arrive."
        )
    if qid == "housing":
        rent = num("housing")
        return f"That’s {rent / pay:.0%} of your take-home pay." if rent and pay else ""
    if qid == "retired_spending":
        ret = num("retired_spending")
        return (
            f"Your “enough” would be {_money(ret * 25)}, est. That’s 25 times this." if ret else ""
        )
    if qid == "childcare":
        ages = [int(x) for x in (a.get("kid_ages") or [])]
        if not ages:
            return "Add a child to see when this ends."
        if not num("childcare"):
            return "Leave this blank if you don’t pay for any."
        end = childcare_end_default(ages, today)
        return (
            f"Some of this should end around {end[:4]}, when your youngest starts school."
            if end
            else "Pyggy will ask when you expect this to end."
        )
    if qid == "college":
        if a.get("college") in (None, "No"):
            return ""
        years = sorted({today.year + 18 - int(x) for x in (a.get("kid_ages") or []) if int(x) < 18})
        if not years:
            return ""
        joined = ", ".join(str(y) for y in years[:-1]) + (" and " if len(years) > 1 else "")
        joined += str(years[-1])
        return (
            f"College would start around {joined}, est. Pyggy adds a goal for "
            f"{'it' if len(years) == 1 else 'each'}."
        )
    if qid in ("has_529", "invested_529", "balance_529"):
        has, inv = a.get("has_529"), a.get("invested_529")
        if has == "No":
            return "Pyggy will suggest looking into one. Your state may give a tax break too."
        if has == "Not sure":
            return "Pyggy will add it to your suggestions, with a short explanation."
        if inv == "Yes":
            return "Pyggy will count this toward your college goals."
        if inv == "Not sure":
            return "Pyggy will remind you to check. It’s on the plan’s website."
        if inv == "No, it’s in cash":
            return "Pyggy will count this, and suggest choosing an investment for it."
        return ""
    if qid == "towns":
        n = len(a.get("towns") or [])
        if not n:
            return "Add at least one, or skip and choose later."
        card = (
            " To search for homes, RentCast asks for a card even for its free plan. Pyggy "
            "never goes past the free 50 requests a month, so you’re never charged."
        )
        return (
            f"{n} {'town' if n == 1 else 'towns'}. Searching them all on Buy a home uses one "
            f"RentCast request per town, and Pyggy allows itself {RENTCAST_MONTHLY_CAP} a "
            "month." + card
        )
    if qid == "kids" and a.get("kids") == "Yes":
        return (
            "Pyggy will suggest a cushion to build first, and add a What if on Retirement "
            "for the extra cost. You can turn this off any time."
        )
    return ""


def picture(a: Answers) -> list[tuple[str, str]]:
    """The side panel, "Your picture so far"."""
    rows: list[tuple[str, str]] = []
    if a.get("who"):
        rows.append(("Planning for", str(a["who"])))
    kids = a.get("kid_ages") or []
    if a.get("kids") == "Yes" and kids:
        rows.append(("Children", ", ".join("under 1" if int(k) == 0 else str(k) for k in kids)))
    if _num(a.get("pay")):
        rows.append(("Take-home", f"{_money(float(_num(a.get('pay')) or 0))} a month"))
    if _num(a.get("housing")):
        rows.append(("Housing", f"{_money(float(_num(a.get('housing')) or 0))} a month"))
    if a.get("emergency"):
        rows.append(("Emergency cushion", str(a["emergency"])))
    if _num(a.get("retired_spending")):
        rows.append(("“Enough”", _money(float(_num(a.get("retired_spending")) or 0) * 25)))
    if a.get("saving"):
        rows.append(("Goals", str(len(a["saving"]))))
    return rows


def tabs_you_will_see(a: Answers) -> list[str]:
    own = set(a.get("own") or [])
    tabs = [
        "Today",
        "Finances",
        "This month",
        "Where it went",
        "Retirement",
        "When to quit",
        "Investments",
        "Goals",
    ]
    if BUYING in own or not own:
        tabs.append("Buy a home")
    if own & {OWN_HOME, RENTAL}:
        tabs.append("Property")
    return [*tabs, "Suggestions"]


def options_for(question: Question, answers: Answers) -> tuple[str, ...]:
    """Two sets of keys means two people: "Just me" isn't offered. "Something else" (two
    people who share costs but aren't partners) leaves out joint tax filing."""
    opts = question.options
    if question.id == "who" and answers.get("two_linked"):
        return tuple(o for o in opts if o != "Just me")
    if question.id == "filing" and answers.get("who") == "Something else":
        return tuple(o for o in opts if o != "Married, filing jointly")
    return opts
