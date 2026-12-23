"""The assistant's guardrails.

What the model is told (local and cloud differ), and what is taken out before anything is sent
to a cloud provider:

- never sent anywhere: keys, tokens and passwords (any value from the password store is cut out
  word for word), account and card numbers, email addresses and phone numbers;
- names: only first names (or "person 1" / "person 2" when there are none); a full name typed
  into a question is cut down to the first name;
- amounts: sent as they are, or rounded to the nearest $100 when the person asks for that.

Local models get the same tool results without the cloud redaction, because nothing leaves the
computer. Every figure still comes from Pyggy's own lookups; the model never does the maths.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ROUND_TO = Decimal(100)
LONG_NUMBER = re.compile(r"(?<![\d.,$])\d(?:[ -]?\d){7,}(?![\d.,])")  # 8+ digits: an account
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)")

_SHARED = """You are the assistant inside Pyggy, a personal finance app that runs on the person's
own computer. You answer questions about their own money.

How you work:
- Get every figure from the tools. Never estimate a figure the tools can give you, and never do
  arithmetic yourself: use the scenario and retirement tools for what-ifs. If a tool can't give
  you something, say so plainly.
- Say which Pyggy tab a figure comes from when it helps (Finances, Investments, Retirement).
- Keep "est." on estimates, and give the date of prices and balances when they matter.
- You can't change anything, move money or place trades. To change something in Pyggy, tell
  the person where to do it.
- Use first names, or "partner" or "they". Never husband, wife, he or she. Children by age only.
- Never rank the two people or say who does better.
- Short, plain answers. Lead with the answer, then the figures behind it."""

LOCAL_RULES = """
This model runs on the person's own computer, so you may also give your own view: predictions
about markets, and recommendations, including whether to buy or sell something. When you do,
put it in a separate paragraph that starts with "My view:" and keep it apart from Pyggy's
figures. Base it on the figures from the tools, and say what would change your mind."""

CLOUD_RULES = """
Don't predict prices or markets and don't recommend buying or selling anything. You can explain
figures and run what-ifs the person asks for, including "what if the market falls 20%" and "what
if I sold X and bought Y", and lay out the trade-offs without choosing for them."""

CLOUD_OPINIONS = """
The person has allowed opinions from cloud models: you may give your own view, as a separate
paragraph that starts with "My view:", kept apart from Pyggy's figures."""


def system_prompt(local: bool, cloud_opinions: bool = False, names: Iterable[str] = ()) -> str:
    rules = LOCAL_RULES if local else (CLOUD_OPINIONS if cloud_opinions else CLOUD_RULES)
    people = ", ".join(n for n in names if n)
    who = f"\nThe people in this household: {people}." if people else ""
    return _SHARED + rules + who


class Redactor:
    """Takes out what must never leave the computer. Used on everything sent to the cloud."""

    def __init__(
        self,
        secret_values: Iterable[str] = (),
        full_names: Mapping[str, str] | None = None,
        round_amounts: bool = False,
    ) -> None:
        # Longest first, so a secret that contains another is removed whole.
        self.secrets = sorted(
            {s for s in secret_values if s and len(s) >= 6}, key=len, reverse=True
        )
        self.full_names = dict(full_names or {})  # full name -> what to send instead
        self.round_amounts = round_amounts

    def text(self, value: str) -> str:
        for secret in self.secrets:
            value = value.replace(secret, "[removed]")
        for full, short in sorted(self.full_names.items(), key=lambda kv: len(kv[0]), reverse=True):
            if full and full != short:
                value = re.sub(re.escape(full), short, value, flags=re.IGNORECASE)
        value = EMAIL.sub("[email removed]", value)
        value = PHONE.sub("[phone removed]", value)
        return LONG_NUMBER.sub("[number removed]", value)

    def amount(self, value: Decimal) -> Decimal:
        if not self.round_amounts or abs(value) < ROUND_TO:
            return value
        return (value / ROUND_TO).quantize(Decimal(1), ROUND_HALF_UP) * ROUND_TO


def to_json_ready(value: Any, redactor: Redactor | None = None) -> Any:
    """Tool results as plain JSON values. Money is a Decimal in the tools; here it becomes a
    number (rounded to the nearest $100 when asked). Text is redacted for the cloud."""
    if isinstance(value, Decimal):
        v = redactor.amount(value) if redactor else value
        return float(v.quantize(Decimal("0.01")))
    if isinstance(value, str):
        return redactor.text(value) if redactor else value
    if isinstance(value, Mapping):
        return {str(k): to_json_ready(v, redactor) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [to_json_ready(v, redactor) for v in value]
    return value
