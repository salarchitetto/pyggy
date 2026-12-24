import httpx
import pytest


def _refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("tests never reach the internet", request=request)


@pytest.fixture(scope="session", autouse=True)
def _no_update_checks_reach_github():
    """The app-update check runs after a refresh; in tests it always finds no internet. Set for
    the whole run and never undone: a check's thread can outlive the test that started it."""
    from pyggy.updates import check

    check.DEFAULT_TRANSPORT = httpx.MockTransport(_refuse)


@pytest.fixture(autouse=True)
def _no_dialog_waits_for_a_click(monkeypatch):
    """A message box nobody expected would wait forever for a click and hang the run. Fail
    the test instead, naming the box. Tests that expect one patch it themselves."""
    from PySide6.QtWidgets import QMessageBox

    def unexpected(kind):
        def box(*args, **_kwargs):
            words = " | ".join(str(a) for a in args[1:3])
            raise AssertionError(f"unexpected {kind} box: {words}")

        return box

    for kind in ("warning", "critical", "information", "question"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(unexpected(kind)))

    def exec_box(self):
        raise AssertionError(f"unexpected message box: {self.windowTitle()} | {self.text()}")

    monkeypatch.setattr(QMessageBox, "exec", exec_box)
