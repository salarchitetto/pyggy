"""Installing safely, on every system, and putting everything back when a step fails.

Every failure case ends the same way: the old version is in place and opens with all its
data, and the keys in the password store are exactly as they were.
"""

from __future__ import annotations

import errno
from dataclasses import dataclass
from pathlib import Path

import pytest

from pyggy.updates import apply, safety
from pyggy.updates import check as checker
from pyggy.updates import download as dl
from pyggy.updates import manifest as mf
from pyggy.updates.install_kind import Install
from pyggy.updates.installers import for_kind
from tests.updates.conftest import (
    NEW,
    OLD,
    FakeGitHub,
    FakeRunner,
    appimage_bytes,
    installed_version,
    mac_zip,
    make_mac_app,
    make_windows_app,
    signed,
    windows_installer,
)

KINDS = ("appimage", "windows", "macos")
BIG = 10**12


@dataclass
class Rig:
    kind: str
    install: Install
    manifest: mf.Manifest
    staged: Path
    runner: FakeRunner
    layout: apply.Layout
    household: object
    secrets_before: dict

    @property
    def installer(self):
        return for_kind(self.kind, self.runner)

    def prepare(self, **kw):
        args = {
            "layout": self.layout,
            "install": self.install,
            "installer": self.installer,
            "manifest": self.manifest,
            "staged": self.staged,
            "data": self.household.data(),
            "reopen": True,
            "current": OLD,
            "pid": 999,
            "space": lambda _p: BIG,
        }
        args.update(kw)
        return apply.prepare(**args)

    def helper(self, clock, installer=None, alive=lambda _pid: False, **kw):
        return apply.run_helper(
            self.layout,
            installer=installer or self.installer,
            runner=self.runner,
            alive=alive,
            clock=clock,
            **kw,
        )

    def assert_old_version_opens_with_all_its_data(self, counts, note):
        assert installed_version(self.kind, self.install.target) == OLD
        db = self.household.open()  # as the old version opens it, database changes and all
        db.close()
        assert self.household.counts() == counts
        assert self.household.note() == note
        assert self.household.store._data == self.secrets_before  # keys never touched


def _make(kind, tmp_path, household, keys, layout) -> Rig:
    names = mf.asset_names(NEW)
    if kind == "appimage":
        target = tmp_path / "Applications" / "pyggy.AppImage"
        target.parent.mkdir()
        target.write_bytes(appimage_bytes(OLD))
        target.chmod(0o755)
        body, install = appimage_bytes(NEW), Install(kind, target, target)
        folder, name = target.parent, f".{NEW}.pyggy-update"
    elif kind == "windows":
        target = make_windows_app(tmp_path / "Programs" / "Pyggy", OLD)
        body, install = windows_installer(NEW), Install(kind, target, target / "Pyggy.exe")
        folder, name = layout.downloads, None
    else:
        target = make_mac_app(tmp_path / "Applications", OLD)
        exe = target / "Contents" / "MacOS" / "Pyggy"
        body, install = mac_zip(NEW), Install(kind, target, exe)
        folder, name = layout.downloads, None
    data, sig = signed(keys, files={names[kind]: body})
    manifest = mf.load_verified(data, sig, [keys.public])
    hub = FakeGitHub(data, sig, files={names[kind]: body})
    with checker.make_client(hub.transport) as client:
        staged = dl.download(client, manifest.asset(kind), folder, name=name)
    runner = FakeRunner(layout, household)
    return Rig(
        kind, install, manifest, staged, runner, layout, household, dict(household.store._data)
    )


@pytest.fixture(params=KINDS)
def rig(request, tmp_path, household, keys, layout) -> Rig:
    return _make(request.param, tmp_path, household, keys, layout)


def test_update_installs_checks_itself_and_opens(rig, clock):
    counts, note = rig.household.counts(), rig.household.note()
    plan = rig.prepare()
    assert Path(plan.db_backup).exists()
    assert set(plan.secrets) == set(rig.secrets_before)  # names only
    assert not any(v in Path(rig.layout.plan).read_text() for v in rig.secrets_before.values())
    assert rig.helper(clock) == apply.VERIFIED
    assert installed_version(rig.kind, rig.install.target) == NEW
    assert rig.household.counts() == counts and rig.household.note() == note
    assert rig.household.store._data == rig.secrets_before
    verify, reopen = rig.runner.started
    assert "--verify-update" in verify and reopen == [
        str(rig.installer.executable(rig.install.target))
    ]
    note_at_start = apply.at_start(rig.layout, current=NEW, alive=lambda _p: False)
    assert note_at_start == apply.StartNote("done", NEW, OLD)
    assert apply.at_start(rig.layout, current=NEW, alive=lambda _p: False) is None  # once


def _back(rig):
    return apply.at_start(rig.layout, current=OLD, alive=lambda _p: False)


def test_crash_during_install_puts_the_old_version_back(rig, clock):
    counts, note = rig.household.counts(), rig.household.note()
    rig.prepare()
    real = rig.installer

    class Crashes:
        kind = real.kind
        keep_previous, executable, restore = real.keep_previous, real.executable, real.restore

        def install(self, staged, target, work):
            real.install(staged, target, work)  # the new files are in place...
            raise RuntimeError("the computer crashed")  # ...and then it stops

    assert rig.helper(clock, installer=Crashes()) == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)
    assert rig.runner.started[-1] == [str(real.executable(rig.install.target))]  # old one opens
    assert _back(rig) == apply.StartNote("back", NEW, OLD)


def test_windows_installer_stopping_half_way(tmp_path, household, keys, layout, clock):
    rig = _make("windows", tmp_path, household, keys, layout)
    counts, note = household.counts(), household.note()
    rig.prepare()
    rig.runner.installer_half_way = True
    assert rig.helper(clock) == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)
    assert (rig.install.target / "_internal" / "lib.dll").read_text() == f"lib {OLD}"


def test_failed_database_change_puts_the_backup_back(rig, clock):
    counts, note = rig.household.counts(), rig.household.note()
    rig.prepare()
    h = rig.household

    def broken_changes():
        db = h.open()
        db.execute("DELETE FROM settings")  # a database change that gets half way...
        db.execute("CREATE TABLE half_done (x INTEGER)")
        db.close()
        raise RuntimeError("database change 41 failed")  # ...then fails

    rig.runner.new_version = lambda _cmd: apply.verify_new_version(
        rig.layout, open_db=broken_changes, store=h.store, current=NEW
    )
    assert rig.helper(clock) == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)
    assert "database change 41 failed" in apply.load_plan(rig.layout).message


def test_new_version_that_cant_read_the_keys_is_not_kept(rig, clock):
    counts, note = rig.household.counts(), rig.household.note()
    rig.prepare()
    h = rig.household

    class Locked:  # the new version is refused by the password store
        def get(self, name):
            return None if name.startswith("token:") else h.store.get(name)

    rig.runner.new_version = lambda _cmd: apply.verify_new_version(
        rig.layout, open_db=h.open, store=Locked(), current=NEW
    )
    assert rig.helper(clock) == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)


@pytest.mark.parametrize("code", [139, None])  # crashes at start, or never answers
def test_new_version_that_doesnt_start(rig, clock, code):
    counts, note = rig.household.counts(), rig.household.note()
    rig.prepare()
    rig.runner.new_version = lambda _cmd: code
    assert rig.helper(clock) == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)


def test_wrong_version_installed_is_not_kept(rig, clock):
    counts, note = rig.household.counts(), rig.household.note()
    rig.prepare()
    h = rig.household
    rig.runner.new_version = lambda _cmd: apply.verify_new_version(
        rig.layout, open_db=h.open, store=h.store, current="0.5.9"
    )
    assert rig.helper(clock) == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)


def test_helper_stopped_part_way_is_put_back_at_the_next_start(rig, clock):
    """Power cut while installing: the next start puts the backup back."""
    counts, note = rig.household.counts(), rig.household.note()
    plan = rig.prepare()
    apply.set_status(rig.layout, plan, apply.INSTALLED)
    db = rig.household.open()
    db.execute("DELETE FROM settings")  # the new version had started changing things
    db.close()
    assert _back(rig) == apply.StartNote("back", NEW, OLD)
    rig.assert_old_version_opens_with_all_its_data(counts, note)


def test_start_while_the_helper_is_working_waits(rig):
    plan = rig.prepare()
    plan.helper_pid = 4321
    apply.set_status(rig.layout, plan, apply.INSTALLING)
    note = apply.at_start(rig.layout, current=OLD, alive=lambda pid: pid == 4321)
    assert note is not None and note.kind == "busy"


def test_pyggy_that_doesnt_close_is_left_alone(rig, clock):
    counts, note = rig.household.counts(), rig.household.note()
    rig.prepare()
    assert rig.helper(clock, alive=lambda _pid: True) == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)
    assert rig.runner.started == []


# -- before closing: nothing changes when a check fails ----------------------------------------
def _nothing_changed(rig, counts, note):
    rig.assert_old_version_opens_with_all_its_data(counts, note)
    assert not rig.layout.plan.exists()
    assert not any(rig.layout.backups.glob("*.db")) if rig.layout.backups.exists() else True


def test_tampered_file_is_refused_before_closing(rig):
    counts, note = rig.household.counts(), rig.household.note()
    rig.staged.write_bytes(rig.staged.read_bytes()[:-1] + b"!")  # changed after the download
    with pytest.raises(apply.PrepareError) as err:
        rig.prepare()
    assert err.value.reason == "unsafe" and not rig.staged.exists()
    _nothing_changed(rig, counts, note)


def test_older_version_is_refused_before_closing(rig):
    counts, note = rig.household.counts(), rig.household.note()
    with pytest.raises(apply.PrepareError) as err:
        rig.prepare(current="0.9.0")
    assert err.value.reason == "older"
    _nothing_changed(rig, counts, note)


def test_full_disk_before_closing(rig, monkeypatch):
    counts, note = rig.household.counts(), rig.household.note()
    with pytest.raises(apply.PrepareError) as err:
        rig.prepare(space=lambda _p: 1000)
    assert err.value.reason == "disk"
    _nothing_changed(rig, counts, note)

    real = rig.installer

    class FillsUp:
        kind = real.kind
        executable, install, restore = real.executable, real.install, real.restore

        def keep_previous(self, target, folder):
            folder.mkdir(parents=True, exist_ok=True)
            raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.raises(apply.PrepareError) as err:
        rig.prepare(installer=FillsUp())  # the disk fills while keeping a copy
    assert err.value.reason == "disk"
    _nothing_changed(rig, counts, note)


def test_backup_that_doesnt_open_stops_the_update(rig, monkeypatch):
    counts, note = rig.household.counts(), rig.household.note()

    def bad(*_a, **_k):
        raise RuntimeError("the backup doesn't hold the same rows as the database")

    monkeypatch.setattr(safety, "verify_snapshot", bad)
    with pytest.raises(apply.PrepareError) as err:
        rig.prepare()
    assert err.value.reason == "backup"
    _nothing_changed(rig, counts, note)


def test_backup_opens_and_matches(household, tmp_path):
    dest = tmp_path / "snap.db"
    db = household.open()
    safety.back_up(db, household.key, dest)
    db.close()
    db = household.open()
    db.execute("DELETE FROM settings")
    db.close()
    safety.put_back(dest, household.db_path)
    assert household.note() == "Sam and Alex, sample numbers only"
    assert dest.exists()  # the backup is kept


def test_locked_with_a_password_checks_after_unlocking(rig, clock):
    """With a password, the new version's check can't open the data until it's unlocked:
    it checks then, and goes back if it can't read the keys."""
    rig.prepare()
    h = rig.household
    rig.runner.new_version = lambda _cmd: apply.verify_new_version(
        rig.layout, open_db=None, store=h.store, current=NEW
    )
    assert rig.helper(clock) == apply.VERIFIED_NO_DB
    assert apply.at_start(rig.layout, current=NEW, alive=lambda _p: False).kind == "done"
    assert apply.after_open(rig.layout, store=h.store, current=NEW)
    assert apply.load_plan(rig.layout).status == apply.REPORTED


def test_rollback_after_unlock_puts_everything_back(rig, clock):
    counts, note = rig.household.counts(), rig.household.note()
    plan = rig.prepare()
    h = rig.household
    rig.runner.new_version = lambda _cmd: apply.verify_new_version(
        rig.layout, open_db=None, store=h.store, current=NEW
    )
    rig.helper(clock)
    db = h.open()
    db.execute("DELETE FROM settings")  # the database change after unlocking breaks things
    db.close()
    plan = apply.load_plan(rig.layout)
    apply.set_status(rig.layout, plan, apply.FAILED, "database change failed")
    status = apply.run_rollback(
        rig.layout, installer=rig.installer, runner=rig.runner, alive=lambda _p: False, clock=clock
    )
    assert status == apply.ROLLED_BACK
    rig.assert_old_version_opens_with_all_its_data(counts, note)


def test_helper_modes_need_a_plan(monkeypatch):
    import sys

    from pyggy import __main__

    for flag in ("--apply-update", "--verify-update", "--rollback-update"):
        monkeypatch.setattr(sys, "argv", ["pyggy", flag])
        assert __main__.main() == 2  # no plan given: nothing happens, no window opens
