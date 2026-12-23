"""Install an update safely, and put everything back if any step fails.

The steps, in order:

1. **In Pyggy, before closing** (``prepare``): the download is checked again against the
   signed SHA-256 and must be newer than this version; there must be room on the disk; any
   sync has finished (the window waits for it); the database is backed up and the backup is
   opened and compared row for row; the names of the keys Pyggy can read are noted; and a
   copy of this version of the app is kept. Then the plan is written and the helper starts.
   If anything fails here, nothing has changed.
2. **The helper** (``run_helper``) is the kept copy of the old version, so it isn't in the
   way of the install. It waits for Pyggy to close, installs, then runs the new version once
   with ``--verify-update``: it must start, open the database (which runs its database
   changes) and read every key the old version could. Only then is it opened normally.
3. **If any step fails**, the helper puts the old version and the database backup back, and
   the old version says so when it opens. If the helper itself is stopped part way (power
   cut, crash), the next start notices the unfinished plan and puts the backup back.

The keys and sign-ins in the OS password store are never written, moved or deleted.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pyggy import __version__
from pyggy.storage.db import Database
from pyggy.storage.secrets import SecretStore
from pyggy.updates import safety, versions
from pyggy.updates.download import SPACE_MARGIN, free_bytes, matches
from pyggy.updates.install_kind import Install
from pyggy.updates.installers import Installer, Runner, pid_alive
from pyggy.updates.manifest import Manifest

log = logging.getLogger(__name__)

# Plan status, in order. A plan that stops before "verified" is put back.
READY, INSTALLING, INSTALLED, VERIFIED, VERIFIED_NO_DB = (
    "ready",
    "installing",
    "installed",
    "verified",
    "verified-no-db",  # locked with a password: the database is checked after unlocking
)
FAILED, ROLLING_BACK, ROLLED_BACK, REPORTED = "failed", "rolling-back", "rolled-back", "reported"
UNFINISHED = frozenset({READY, INSTALLING, INSTALLED, FAILED, ROLLING_BACK})

CLOSE_TIMEOUT = 120.0  # seconds for Pyggy to close before the helper gives up
VERIFY_TIMEOUT = 300.0  # the new version's own check (a keychain prompt may need answering)
STALE_AFTER = timedelta(minutes=45)  # a helper that hasn't written for this long is gone
KEEP_INSTALLERS = 2


class PrepareError(RuntimeError):
    """``reason``: disk, unsafe, older, backup or copy. Nothing has changed."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Layout:
    """Where update files live: ``<data folder>/updates``."""

    root: Path

    @property
    def plan(self) -> Path:
        return self.root / "plan.json"

    @property
    def downloads(self) -> Path:
        return self.root / "downloads"

    @property
    def previous(self) -> Path:
        return self.root / "previous"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def work(self) -> Path:
        return self.root / "work"

    @property
    def log(self) -> Path:
        return self.root / "helper.log"

    @classmethod
    def default(cls) -> Layout:
        from pyggy import paths

        return cls(paths.data_dir() / "updates")


@dataclass(slots=True)
class Plan:
    from_version: str
    to_version: str
    kind: str
    target: str
    staged: str
    previous: str = ""
    db_path: str | None = None
    db_backup: str | None = None
    secrets: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # What's new, for "You're on Pyggy 1.0"
    reopen: bool = True
    old_pid: int = 0
    helper_pid: int | None = None
    status: str = READY
    message: str = ""
    updated_at: str = ""


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def save_plan(layout: Layout, plan: Plan) -> Plan:
    plan.updated_at = now_iso()
    layout.root.mkdir(parents=True, exist_ok=True)
    tmp = layout.plan.with_name("plan.json.partial")
    tmp.write_text(json.dumps(asdict(plan), indent=2), "utf-8")
    os.replace(tmp, layout.plan)
    return plan


def load_plan(layout: Layout) -> Plan | None:
    try:
        raw = json.loads(layout.plan.read_text("utf-8"))
        return Plan(**{k: v for k, v in raw.items() if k in Plan.__dataclass_fields__})
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        log.exception("unreadable update plan")
        return None


def set_status(layout: Layout, plan: Plan, status: str, message: str = "") -> Plan:
    plan.status = status
    if message:
        plan.message = message
    log.info("update %s -> %s: %s %s", plan.from_version, plan.to_version, status, message)
    return save_plan(layout, plan)


# -- 1. in Pyggy, before closing ---------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Data:
    """The open database, for the backup. None in the sample household (nothing to keep)."""

    db_path: Path
    key: str
    secrets: SecretStore
    key_source: str
    open_db: Callable[[], Database]


def prepare(
    *,
    layout: Layout,
    install: Install,
    installer: Installer,
    manifest: Manifest,
    staged: Path,
    data: Data | None,
    reopen: bool,
    current: str = __version__,
    pid: int | None = None,
    space: Callable[[Path], int] = free_bytes,
    on_step: Callable[[str], None] | None = None,
) -> Plan:
    """Everything that must be true before Pyggy closes for the install. Raises
    PrepareError and leaves no trace when it isn't."""
    if not versions.is_newer(manifest.version, current):
        raise PrepareError("older", f"{manifest.version} isn't newer than {current}")
    asset = manifest.asset(install.kind)
    if asset is None or install.target is None:
        raise PrepareError("unsafe", "no download for this system")
    if not matches(staged, asset):
        staged.unlink(missing_ok=True)
        raise PrepareError("unsafe", "the download changed after it was checked")
    target = install.target
    layout.root.mkdir(parents=True, exist_ok=True)
    needed = safety.tree_size(target) + SPACE_MARGIN
    if data is not None and data.db_path.exists():
        needed += 2 * data.db_path.stat().st_size
    if space(layout.root) < needed:
        raise PrepareError("disk", "not enough free space to keep a copy and a backup")

    backup: Path | None = None
    previous: Path | None = None
    try:
        names: list[str] = []
        if data is not None:
            if on_step:
                on_step("backup")
            backup = layout.backups / f"pyggy-before-{manifest.version}.db"
            db = data.open_db()
            try:
                safety.back_up(db, data.key, backup)
            finally:
                db.close()
            names = safety.readable_secrets(data.secrets, data.key_source)
        if on_step:
            on_step("copy")
        previous = installer.keep_previous(target, layout.previous / current)
        plan = Plan(
            from_version=current,
            to_version=manifest.version,
            kind=install.kind,
            target=str(target),
            staged=str(staged),
            previous=str(previous),
            db_path=str(data.db_path) if data is not None else None,
            db_backup=str(backup) if backup is not None else None,
            secrets=names,
            notes=list(manifest.notes),
            reopen=reopen,
            old_pid=pid if pid is not None else os.getpid(),
        )
        return save_plan(layout, plan)
    except PrepareError:
        raise
    except OSError as exc:
        _undo_prepare(layout, backup, previous)
        raise PrepareError("disk", f"couldn't keep a copy or a backup: {exc}") from exc
    except Exception as exc:
        _undo_prepare(layout, backup, previous)
        raise PrepareError("backup", f"the backup didn't work: {exc}") from exc


def _undo_prepare(layout: Layout, backup: Path | None, previous: Path | None) -> None:
    if backup is not None:
        backup.unlink(missing_ok=True)
    if previous is not None:
        shutil.rmtree(previous.parent, ignore_errors=True)
    layout.plan.unlink(missing_ok=True)


def start_helper(layout: Layout, plan: Plan, installer: Installer, runner: Runner) -> None:
    """Start the kept copy of this version as the helper; Pyggy closes right after."""
    exe = installer.executable(Path(plan.previous))
    proc = runner.start([str(exe), "--apply-update", str(layout.plan)])
    plan.helper_pid = proc.pid
    save_plan(layout, plan)


# -- 2. the helper -----------------------------------------------------------------------------
@dataclass
class Clock:
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic


def _wait_for(condition: Callable[[], bool], timeout: float, clock: Clock) -> bool:
    end = clock.monotonic() + timeout
    while not condition():
        if clock.monotonic() >= end:
            return False
        clock.sleep(0.25)
    return True


def run_helper(
    layout: Layout,
    *,
    installer: Installer,
    runner: Runner,
    alive: Callable[[int | None], bool] = pid_alive,
    clock: Clock | None = None,
    on_step: Callable[[str], None] | None = None,
    close_timeout: float = CLOSE_TIMEOUT,
    verify_timeout: float = VERIFY_TIMEOUT,
) -> str:
    """Install the planned update. Returns the final status: verified (or verified-no-db),
    rolled-back, or failed when nothing was changed."""
    clock = clock or Clock()
    plan = load_plan(layout)
    if plan is None or plan.status != READY:
        return FAILED
    plan.helper_pid = os.getpid()
    set_status(layout, plan, INSTALLING)
    if not _wait_for(lambda: not alive(plan.old_pid), close_timeout, clock):
        # Pyggy is still open, so nothing was touched: leave its data alone.
        set_status(layout, plan, ROLLED_BACK, "Pyggy didn't close, so nothing was installed")
        return ROLLED_BACK
    target, staged = Path(plan.target), Path(plan.staged)
    if on_step:
        on_step("install")
    try:
        installer.install(staged, target, layout.work)
    except Exception as exc:
        log.exception("install failed")
        return roll_back(layout, plan, installer, runner, f"install failed: {exc}")
    set_status(layout, plan, INSTALLED)

    try:
        proc = runner.start(
            [str(installer.executable(target)), "--verify-update", str(layout.plan)]
        )
    except Exception as exc:
        return roll_back(layout, plan, installer, runner, f"the new version didn't start: {exc}")
    finished = _wait_for(lambda: proc.poll() is not None, verify_timeout, clock)
    code = proc.poll()
    after = load_plan(layout) or plan
    if not finished:
        with contextlib.suppress(Exception):
            proc.kill()
        return roll_back(layout, after, installer, runner, "the new version didn't answer")
    if code != 0 or after.status not in (VERIFIED, VERIFIED_NO_DB):
        reason = after.message or f"the new version stopped with code {code}"
        return roll_back(layout, after, installer, runner, reason)

    if on_step:
        on_step("open")
    tidy(layout, after)
    if after.reopen:
        with contextlib.suppress(Exception):
            runner.start([str(installer.executable(target))])
    return after.status


def roll_back(
    layout: Layout, plan: Plan, installer: Installer, runner: Runner | None, reason: str
) -> str:
    """Put the old version and the database backup back. Called by the helper, or by the
    new version when its database changes fail after unlocking."""
    set_status(layout, plan, ROLLING_BACK, reason)
    try:
        if plan.previous and Path(plan.previous).exists():
            installer.restore(Path(plan.previous), Path(plan.target))
        restore_data(plan)
    except Exception as exc:
        log.exception("couldn't put the old version back")
        set_status(layout, plan, FAILED, f"{reason}; putting it back failed: {exc}")
        return FAILED
    with contextlib.suppress(OSError):
        Path(plan.staged).unlink(missing_ok=True)
    set_status(layout, plan, ROLLED_BACK, reason)
    if plan.reopen and runner is not None:
        with contextlib.suppress(Exception):
            runner.start([str(installer.executable(Path(plan.target)))])
    return ROLLED_BACK


def restore_data(plan: Plan) -> None:
    if plan.db_backup and plan.db_path:
        safety.put_back(Path(plan.db_backup), Path(plan.db_path))


def tidy(layout: Layout, plan: Plan) -> None:
    """After a good update: the download goes (Windows keeps its last two installers, so the
    previous version can be installed again), and older copies and backups go."""
    staged = Path(plan.staged)
    if plan.kind != "windows":
        with contextlib.suppress(OSError):
            staged.unlink(missing_ok=True)
    else:
        installers = sorted(
            layout.downloads.glob("Pyggy-Setup-*.exe"), key=lambda p: p.stat().st_mtime
        )
        for old in installers[:-KEEP_INSTALLERS]:
            with contextlib.suppress(OSError):
                old.unlink()
    keep_backup = Path(plan.db_backup).name if plan.db_backup else None
    for old in layout.backups.glob("pyggy-before-*.db"):
        if old.name != keep_backup:
            with contextlib.suppress(OSError):
                old.unlink()
    keep_copy = Path(plan.previous).parent.name if plan.previous else None
    if layout.previous.is_dir():
        for folder in layout.previous.iterdir():
            if folder.name != keep_copy:
                shutil.rmtree(folder, ignore_errors=True)
    shutil.rmtree(layout.work, ignore_errors=True)


# -- 2b. the new version checks itself (``--verify-update``) -----------------------------------
def verify_new_version(
    layout: Layout,
    *,
    open_db: Callable[[], Database] | None,
    store: SecretStore | None,
    smoke: Callable[[], None] | None = None,
    current: str = __version__,
) -> int:
    """Run by the new version, without a window. 0 when it's good to open."""
    plan = load_plan(layout)
    if plan is None:
        return 2
    if plan.to_version != current:
        set_status(layout, plan, FAILED, f"expected {plan.to_version}, this is {current}")
        return 1
    try:
        if smoke is not None:
            smoke()  # the screens and bundled libraries load
        if open_db is not None:
            db = open_db()  # opening runs the database changes
            try:
                db.execute("SELECT count(*) FROM sqlite_master").fetchone()
            finally:
                db.close()
        if store is not None:
            missing = safety.unreadable_secrets(store, plan.secrets)
            if missing:
                raise RuntimeError(f"can't read {len(missing)} saved key(s) or sign-in(s)")
    except Exception as exc:
        log.exception("the new version failed its own check")
        set_status(layout, plan, FAILED, f"{type(exc).__name__}: {exc}")
        return 1
    set_status(layout, plan, VERIFIED if open_db is not None else VERIFIED_NO_DB)
    return 0


# -- 3. at start: finish, report or put back ----------------------------------------------------
@dataclass(frozen=True, slots=True)
class StartNote:
    """What the window should say: done (on the new version), back (on the old one after it
    was put back) or busy (the helper is still working; don't open)."""

    kind: str
    version: str = ""
    previous: str = ""


def _helper_running(plan: Plan, alive: Callable[[int | None], bool]) -> bool:
    if not alive(plan.helper_pid):
        return False
    try:
        updated = datetime.fromisoformat(plan.updated_at)
    except ValueError:
        return False
    return datetime.now(UTC) - updated < STALE_AFTER


def at_start(
    layout: Layout,
    *,
    current: str = __version__,
    alive: Callable[[int | None], bool] = pid_alive,
) -> StartNote | None:
    """Called first thing when Pyggy opens, before the database."""
    plan = load_plan(layout)
    if plan is None or plan.status == REPORTED:
        return None
    if plan.status in UNFINISHED and _helper_running(plan, alive):
        return StartNote("busy", plan.to_version, plan.from_version)
    if plan.status == VERIFIED and current == plan.to_version:
        set_status(layout, plan, REPORTED)
        return StartNote("done", plan.to_version, plan.from_version)
    if plan.status == VERIFIED_NO_DB and current == plan.to_version:
        return StartNote("done", plan.to_version, plan.from_version)  # reported after unlock
    if plan.status == ROLLED_BACK:
        set_status(layout, plan, REPORTED)
        return StartNote("back", plan.to_version, plan.from_version)
    if plan.status in UNFINISHED and current == plan.from_version:
        # The helper stopped part way (or never started). Put the backup back if the new
        # version may have run; the program in use is the old one already.
        if plan.status != READY:
            try:
                restore_data(plan)
            except Exception:
                log.exception("couldn't put the database backup back")
        set_status(layout, plan, REPORTED, plan.message or "the update was interrupted")
        return StartNote("back", plan.to_version, plan.from_version)
    if plan.status in UNFINISHED and current == plan.to_version:
        # The new version is running but its check didn't finish: check after opening.
        set_status(layout, plan, VERIFIED_NO_DB)
        return StartNote("done", plan.to_version, plan.from_version)
    set_status(layout, plan, REPORTED)
    return None


def after_open(
    layout: Layout,
    *,
    store: SecretStore | None,
    current: str = __version__,
) -> bool:
    """The new version opened the database after unlocking (its database changes ran).
    Finish a check that had to wait, reading the keys too. False when it failed."""
    plan = load_plan(layout)
    if plan is None or plan.status != VERIFIED_NO_DB or plan.to_version != current:
        return True
    missing = safety.unreadable_secrets(store, plan.secrets) if store is not None else []
    if missing:
        set_status(layout, plan, FAILED, f"can't read {len(missing)} saved key(s)")
        return False
    set_status(layout, plan, REPORTED)
    return True


def start_rollback(layout: Layout, plan: Plan, installer: Installer, runner: Runner) -> None:
    exe = installer.executable(Path(plan.previous))
    runner.start([str(exe), "--rollback-update", str(layout.plan)])


def run_rollback(
    layout: Layout,
    *,
    installer: Installer,
    runner: Runner,
    alive: Callable[[int | None], bool] = pid_alive,
    clock: Clock | None = None,
    close_timeout: float = CLOSE_TIMEOUT,
) -> str:
    """``--rollback-update``: wait for the new version to close, then put everything back."""
    clock = clock or Clock()
    plan = load_plan(layout)
    if plan is None or plan.status != FAILED:
        return FAILED
    plan.helper_pid = os.getpid()
    save_plan(layout, plan)
    if not _wait_for(lambda: not alive(plan.old_pid), close_timeout, clock):
        return FAILED
    plan.reopen = True
    return roll_back(layout, plan, installer, runner, plan.message)
