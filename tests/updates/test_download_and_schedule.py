"""Downloading (cut off, tampered, full disk) and when to ask (Later, Skip, security)."""

import errno
from datetime import datetime, timedelta

import pytest

from pyggy.updates import check as checker
from pyggy.updates import download as dl
from pyggy.updates import manifest as mf
from pyggy.updates import schedule
from pyggy.updates.install_kind import Install, can_update_itself, detect
from tests.updates.conftest import AFTER, NEW, OLD, FakeGitHub, appimage_bytes, signed

NAME = f"pyggy-{NEW}-x86_64.AppImage"


def _asset(keys):
    body = appimage_bytes(NEW)
    data, sig = signed(keys, files={NAME: body})
    return mf.load_verified(data, sig, [keys.public]).asset("appimage"), body


def test_good_download_is_kept(tmp_path, keys):
    asset, body = _asset(keys)
    hub = FakeGitHub(files={NAME: body})
    seen = []
    with checker.make_client(hub.transport) as client:
        path = dl.download(client, asset, tmp_path, progress=lambda a, b: seen.append(a))
    assert path.read_bytes() == body
    assert seen[-1] == len(body)


def test_download_cut_off_leaves_nothing(tmp_path, keys):
    asset, body = _asset(keys)
    hub = FakeGitHub(files={NAME: body}, cut_after=100)
    with checker.make_client(hub.transport) as client, pytest.raises(dl.DownloadError) as err:
        dl.download(client, asset, tmp_path)
    assert err.value.reason == "offline"
    assert list(tmp_path.iterdir()) == []


def test_no_internet_download(tmp_path, keys):
    asset, _body = _asset(keys)
    hub = FakeGitHub(offline=True)
    with checker.make_client(hub.transport) as client, pytest.raises(dl.DownloadError) as err:
        dl.download(client, asset, tmp_path)
    assert err.value.reason == "offline"


def test_tampered_download_is_deleted(tmp_path, keys):
    asset, body = _asset(keys)
    hub = FakeGitHub(files={NAME: body}, tamper=True)
    with checker.make_client(hub.transport) as client, pytest.raises(dl.DownloadError) as err:
        dl.download(client, asset, tmp_path)
    assert err.value.reason == "unsafe"
    assert list(tmp_path.iterdir()) == []


def test_bigger_than_signed_is_refused(tmp_path, keys):
    asset, body = _asset(keys)
    hub = FakeGitHub(files={NAME: body + b"extra"})
    with checker.make_client(hub.transport) as client, pytest.raises(dl.DownloadError) as err:
        dl.download(client, asset, tmp_path)
    assert err.value.reason == "unsafe"


def test_full_disk(tmp_path, keys):
    asset, body = _asset(keys)
    hub = FakeGitHub(files={NAME: body})
    with checker.make_client(hub.transport) as client:
        with pytest.raises(dl.DownloadError) as err:  # not enough room before starting
            dl.download(client, asset, tmp_path, space=lambda _p: 10)
        assert err.value.reason == "disk"

        class Full:
            def __init__(self, path):
                self.f = path.open("wb")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()

            def write(self, chunk):
                raise OSError(errno.ENOSPC, "No space left on device")

        with pytest.raises(dl.DownloadError) as err:  # the disk fills up part way
            dl.download(client, asset, tmp_path, opener=Full)
        assert err.value.reason == "disk"
    assert list(tmp_path.iterdir()) == []


# -- when to ask -------------------------------------------------------------------------------
NOW = datetime(2026, 12, 23, 8, 4).astimezone()


def _m(version=NEW, security=False):
    return mf.Manifest(version=version, security=security)


def test_once_a_day_at_most():
    prefs = schedule.UpdatePrefs()
    assert schedule.check_due(prefs, NOW)
    prefs = schedule.checked(prefs, NOW)
    assert not schedule.check_due(prefs, NOW + timedelta(hours=10))
    assert schedule.check_due(prefs, NOW + timedelta(days=1))
    off = schedule.UpdatePrefs(enabled=False)
    assert not schedule.check_due(off, NOW)  # the switch in Settings turns daily checks off


def test_later_is_three_days_skip_is_until_the_next_version():
    prefs = schedule.later(schedule.UpdatePrefs(), _m(), NOW)
    assert not schedule.should_ask(_m(), OLD, prefs, NOW + timedelta(days=2, hours=23))
    assert schedule.should_ask(_m(), OLD, prefs, NOW + timedelta(days=3))
    skipped = schedule.skip(schedule.UpdatePrefs(), _m())
    assert not schedule.should_ask(_m(), OLD, skipped, NOW + timedelta(days=30))
    assert schedule.should_ask(_m(AFTER), OLD, skipped, NOW)  # the next version is offered


def test_security_fix_is_one_day_and_cant_be_skipped():
    fix = _m(security=True)
    prefs = schedule.later(schedule.UpdatePrefs(), fix, NOW)
    assert not schedule.should_ask(fix, OLD, prefs, NOW + timedelta(hours=23))
    assert schedule.should_ask(fix, OLD, prefs, NOW + timedelta(days=1))
    assert not schedule.can_skip(fix)
    with pytest.raises(ValueError):
        schedule.skip(schedule.UpdatePrefs(), fix)
    # even a version skipped earlier is offered again when it's marked as a security fix
    assert schedule.should_ask(fix, OLD, schedule.UpdatePrefs(skipped=NEW), NOW)


def test_older_version_is_never_asked():
    assert not schedule.should_ask(_m("0.4.0"), OLD, schedule.UpdatePrefs(), NOW)


# -- how Pyggy was installed -------------------------------------------------------------------
def test_install_kind_from_the_marker(tmp_path):
    assert detect(frozen=False).kind == "source"
    win = tmp_path / "win" / "Pyggy"
    (win / "_internal").mkdir(parents=True)
    (win / "_internal" / "pyggy-install.json").write_text('{"kind": "windows"}')
    found = detect(frozen=True, executable=win / "Pyggy.exe", bundle_dir=win / "_internal")
    assert found == Install("windows", win, win / "Pyggy.exe")
    assert can_update_itself(found)

    deb = tmp_path / "opt" / "pyggy"
    (deb / "_internal").mkdir(parents=True)
    (deb / "_internal" / "pyggy-install.json").write_text('{"kind": "deb"}')
    found = detect(frozen=True, executable=deb / "pyggy", bundle_dir=deb / "_internal")
    assert found.kind == "deb" and not can_update_itself(found)

    image = tmp_path / "apps" / "pyggy.AppImage"
    image.parent.mkdir()
    image.write_bytes(b"x")
    inner = tmp_path / "mount" / "usr" / "lib" / "pyggy"
    (inner / "_internal").mkdir(parents=True)
    (inner / "_internal" / "pyggy-install.json").write_text('{"kind": "appimage"}')
    found = detect(
        frozen=True,
        executable=inner / "pyggy",
        bundle_dir=inner / "_internal",
        environ={"APPIMAGE": str(image)},
    )
    assert found.kind == "appimage" and found.target == image and can_update_itself(found)
    # no marker at all: an unknown build only gets the download page
    assert detect(frozen=True, executable=tmp_path / "x" / "pyggy").kind == "unknown"
    assert not can_update_itself(Install("source"))
