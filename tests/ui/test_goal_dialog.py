"""Adding a goal through the form (it used to be one comma-separated line)."""

from datetime import date
from decimal import Decimal


def test_the_form_makes_a_goal_the_planner_reads(qtbot):
    from pyggy.ui.goal_dialog import GoalDialog

    d = GoalDialog(None, date(2026, 12, 23), {1: "Sam", 2: "Alex"}, person=2)
    qtbot.addWidget(d)
    d.name.setText("Trip to Lisbon")
    d.target.setText("$4,000")
    d.saved.setText("250")
    d.monthly.setText("0.3k")
    d.has_date.setChecked(True)
    e = d.entry()
    assert e["name"] == "Trip to Lisbon" and Decimal(e["target"]) == 4000
    assert Decimal(e["saved"]) == 250 and Decimal(e["monthly"]) == 300
    assert e["date"] == "2027-12-01" and e["whose"] == "2"
    assert d.summary() == "Added Trip to Lisbon toward $4,000."


def test_the_form_says_what_is_missing(qtbot):
    from pyggy.ui.goal_dialog import GoalDialog

    d = GoalDialog(None, date(2026, 12, 23))
    qtbot.addWidget(d)
    assert d.whose is None  # one person: no "Whose"
    d._check()
    assert "name" in d.error.text()
    d.name.setText("Car")
    d._check()
    assert "target" in d.error.text()
    d.target.setText("lots")
    d._check()
    assert "dollar amount" in d.error.text()
    d.target.setText("12000")
    d._check()
    assert d.result() == d.DialogCode.Accepted and "date" not in d.entry()
