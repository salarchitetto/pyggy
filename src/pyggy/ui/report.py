"""A one-page PDF summary, drawn with Qt (QTextDocument -> QPdfWriter). Not encrypted."""

from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

from finance_core.retirement import month_to_date
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot


def summary_html(s: AppSnapshot) -> str:
    now = s.generated_at
    parts = [
        "<h1>Pyggy summary</h1>",
        f"<p style='color:#666'>Made {now.astimezone():%B %d, %Y at %I:%M %p}. Figures marked "
        "est. are estimates from your own assumptions. This is not financial advice.</p>",
        f"<h2>Net worth: {fmt.money(s.net_worth.total)}</h2>",
        "<table width='100%' cellspacing='0' cellpadding='3'>"
        "<tr><th align='left'>Account</th><th align='left'>Type</th>"
        "<th align='left'>As of</th><th align='right'>Balance</th></tr>",
    ]
    for a in s.accounts:
        bal = a.balance
        if bal is not None and a.account.is_liability:
            bal = -bal
        parts.append(
            f"<tr><td>{escape(a.account.name)}</td><td>{escape(a.type_label)}</td>"
            f"<td>{fmt.when_short(a.balance_as_of, now)}</td>"
            f"<td align='right'>{fmt.money(bal) if bal is not None else '–'}</td></tr>"
        )
    parts.append("</table>")
    f = s.finances
    if f is not None:
        parts.append("<h2>This month</h2>")
        parts.append(f"<p>Spent {fmt.money(f.spent)} of a {fmt.money(f.budget)} budget.</p>")
        if f.runway.months is not None:
            parts.append(
                f"<p>Cash would last {f.runway.months:.1f} months of usual spending, est.</p>"
            )
    r = s.retirement
    if r is not None:
        o = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
        when = (
            f"{month_to_date(r.today, o.reach_mid):%B %Y}"
            if o.reach_mid is not None
            else "not within 60 years"
        )
        parts.append("<h2>Retirement</h2>")
        parts.append(
            f"<p>{o.progress:.0%} of “enough” ({fmt.money(o.enough)}); could reach it "
            f"in {when}, est., at {r.growth_default:.0%} growth.</p>"
        )
    p = s.planner
    if p is not None and p.goals:
        parts.append("<h2>Goals</h2><ul>")
        for g in p.goals:
            parts.append(
                f"<li>{escape(g.name)}: {fmt.money(g.saved)} of "
                f"{fmt.money(g.target) if g.target is not None else 'no amount yet'}</li>"
            )
        parts.append("</ul>")
    return "\n".join(parts)


def write_pdf(snapshot: AppSnapshot, path: Path) -> None:
    writer = QPdfWriter(str(path))
    writer.setPageLayout(
        QPageLayout(
            QPageSize(QPageSize.PageSizeId.Letter),
            QPageLayout.Orientation.Portrait,
            QMarginsF(18, 18, 18, 18),
            QPageLayout.Unit.Millimeter,
        )
    )
    writer.setResolution(96)
    writer.setTitle("Pyggy summary")
    doc = QTextDocument()
    doc.setDefaultStyleSheet(
        "body{font-family:sans-serif;font-size:10pt} h1{font-size:18pt}"
        "h2{font-size:13pt;margin-top:12px} th{border-bottom:1px solid #999}"
    )
    doc.setHtml(summary_html(snapshot))
    rect = writer.pageLayout().paintRectPixels(writer.resolution())
    doc.setPageSize(QSizeF(rect.width(), rect.height()))
    doc.print_(writer)
