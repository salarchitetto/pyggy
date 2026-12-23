"""Town and state suggestions come from bundled Census names: offline, nothing sent."""

from pyggy import reference
from pyggy.ui.completers import state_code, town_completer


def test_every_state_has_towns_and_township_names_are_plain():
    places = reference.us_places()
    states = {s for _n, s in places}
    assert len(places) > 40000 and {"NJ", "NY", "CA", "TX", "DC"} <= states
    assert ("Montclair", "NJ") in places and ("San Francisco", "CA") in places
    assert not any(n.endswith((" township", " city", " CDP")) for n, _s in places)


def test_state_box_takes_a_name_or_a_code():
    assert state_code("nj") == "NJ"
    assert state_code("New Jersey") == "NJ"
    assert state_code("New Jersey (NJ)") == "NJ"


def test_typing_the_start_of_a_town_suggests_it(qtbot):
    from PySide6.QtWidgets import QLineEdit

    edit = QLineEdit()
    qtbot.addWidget(edit)
    completer = town_completer(edit)
    completer.setCompletionPrefix("montcl")
    model = completer.completionModel()
    found = [model.index(i, 0).data() for i in range(completer.completionCount())]
    assert "Montclair, NJ" in found
