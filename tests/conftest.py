import httpx
import pytest


def _refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("tests never reach the internet", request=request)


@pytest.fixture(autouse=True)
def _no_update_checks_reach_github(monkeypatch):
    """The app-update check runs after a refresh; in tests it always finds no internet."""
    from pyggy.updates import check

    monkeypatch.setattr(check, "DEFAULT_TRANSPORT", httpx.MockTransport(_refuse))
