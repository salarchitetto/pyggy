import plistlib
import sys

import pytest

from pyggy import autostart


@pytest.mark.skipif(sys.platform != "linux", reason="Linux autostart file")
def test_linux_autostart_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPIMAGE", "/opt/apps/pyggy x86_64.AppImage")
    assert not autostart.is_enabled()
    autostart.set_enabled(True)
    text = (tmp_path / "autostart" / "pyggy.desktop").read_text()
    assert "Exec='/opt/apps/pyggy x86_64.AppImage' --real --tray" in text
    assert autostart.is_enabled()
    autostart.set_enabled(False)
    assert not autostart.is_enabled()


def test_launch_command_from_source(monkeypatch):
    monkeypatch.delenv("APPIMAGE", raising=False)
    cmd = autostart.launch_command()
    assert cmd[-2:] == ["--real", "--tray"]


def test_launch_agent_plist():
    data = plistlib.loads(autostart.launch_agent(["/Applications/pyggy.app/x", "--tray"]))
    assert data["RunAtLoad"] is True and data["Label"] == autostart.LABEL
