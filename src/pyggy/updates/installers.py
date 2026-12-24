"""How each system swaps Pyggy for the new version, and how it puts the old one back.

- Windows (per-user Inno Setup install): run the new installer silently into the same
  folder. The old folder is copied first, and the downloaded installers are kept, so the
  previous version can always come back.
- macOS: unpack ``Pyggy-<version>-macos.zip``, move the old Pyggy.app aside in its own folder
  (a rename), move the new one in, then remove the old one. A copy of it is kept.
- Linux AppImage: the download sits next to the old file; make it runnable and rename it
  over the old one. A copy of the old file is kept.

Programs are started through a ``Runner`` so tests can use fakes.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol


class InstallError(RuntimeError):
    pass


class Proc(Protocol):
    pid: int

    def poll(self) -> int | None: ...
    def kill(self) -> None: ...


class Runner(Protocol):
    def run(self, cmd: Sequence[str], timeout: float) -> int: ...
    def start(self, cmd: Sequence[str]) -> Proc: ...


class SystemRunner:
    """Real programs. ``start`` detaches, so the child outlives Pyggy closing."""

    def run(self, cmd: Sequence[str], timeout: float) -> int:
        return subprocess.run(  # noqa: S603 - our own installer or system tool, no shell
            list(cmd), timeout=timeout, check=False, stdin=subprocess.DEVNULL
        ).returncode

    def start(self, cmd: Sequence[str]) -> Proc:
        kwargs: dict[str, object] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
        else:
            kwargs["start_new_session"] = True
        return subprocess.Popen(list(cmd), **kwargs)  # type: ignore[call-overload,no-any-return]  # noqa: S603


def pid_alive(pid: int | None) -> bool:
    """Is a process still running? Never sends it anything (os.kill on Windows would end it)."""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        synchronize, wait_timeout = 0x00100000, 0x00000102
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return False
        try:
            return bool(kernel32.WaitForSingleObject(handle, 0) == wait_timeout)
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _clear(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


class Installer(Protocol):
    kind: str

    def keep_previous(self, target: Path, folder: Path) -> Path: ...
    def executable(self, target: Path) -> Path: ...
    def install(self, staged: Path, target: Path, work: Path) -> None: ...
    def restore(self, previous: Path, target: Path) -> None: ...


class WindowsInstaller:
    kind = "windows"
    EXE = "Pyggy.exe"

    def __init__(self, runner: Runner | None = None, timeout: float = 900) -> None:
        self.runner = runner or SystemRunner()
        self.timeout = timeout

    def keep_previous(self, target: Path, folder: Path) -> Path:
        copy = folder / target.name
        _clear(copy)
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copytree(target, copy, symlinks=True)
        return copy

    def executable(self, target: Path) -> Path:
        return target / self.EXE

    def install(self, staged: Path, target: Path, work: Path) -> None:
        work.mkdir(parents=True, exist_ok=True)
        code = self.runner.run(
            [
                str(staged),
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/NOCANCEL",
                "/SP-",
                "/CURRENTUSER",
                f"/DIR={target}",
                f"/LOG={work / 'install.log'}",
            ],
            self.timeout,
        )
        if code != 0:
            raise InstallError(f"the installer stopped with code {code}")
        if not self.executable(target).is_file():
            raise InstallError("the installer finished but Pyggy isn't there")

    def restore(self, previous: Path, target: Path) -> None:
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(previous, target, symlinks=True, dirs_exist_ok=True)


class MacInstaller:
    kind = "macos"

    def __init__(self, runner: Runner | None = None) -> None:
        self.runner = runner or SystemRunner()

    def keep_previous(self, target: Path, folder: Path) -> Path:
        copy = folder / target.name
        _clear(copy)
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copytree(target, copy, symlinks=True)
        return copy

    def executable(self, target: Path) -> Path:
        return target / "Contents" / "MacOS" / "Pyggy"

    def install(self, staged: Path, target: Path, work: Path) -> None:
        out = work / "unpacked"
        _clear(out)
        out.mkdir(parents=True)
        # ditto keeps the app's links, permissions and signature; zipfile would not.
        if self.runner.run(["ditto", "-x", "-k", str(staged), str(out)], 600) != 0:
            raise InstallError("couldn't unpack the update")
        app = out / "Pyggy.app"
        if not self.executable(app).is_file():
            raise InstallError("the update doesn't contain Pyggy.app")
        aside = target.with_name(target.name + ".before-update")
        _clear(aside)
        os.rename(target, aside)  # same folder: one step
        try:
            shutil.move(str(app), str(target))
        except BaseException:
            _clear(target)
            os.rename(aside, target)
            raise
        _clear(aside)

    def restore(self, previous: Path, target: Path) -> None:
        tmp = target.with_name(target.name + ".restoring")
        _clear(tmp)
        shutil.copytree(previous, tmp, symlinks=True)
        _clear(target)
        os.rename(tmp, target)


class AppImageInstaller:
    kind = "appimage"

    def keep_previous(self, target: Path, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        copy = folder / target.name
        shutil.copy2(target, copy)
        return copy

    def executable(self, target: Path) -> Path:
        return target

    def install(self, staged: Path, target: Path, work: Path) -> None:
        del work
        if staged.parent != target.parent:
            raise InstallError("the new AppImage must be downloaded next to the old one")
        staged.chmod(0o755)
        os.replace(staged, target)  # one step: the old file is never half-replaced

    def restore(self, previous: Path, target: Path) -> None:
        tmp = target.with_name(f".{target.name}.restoring")
        shutil.copy2(previous, tmp)
        tmp.chmod(0o755)
        os.replace(tmp, target)


def for_kind(kind: str, runner: Runner | None = None) -> Installer:
    if kind == "windows":
        return WindowsInstaller(runner)
    if kind == "macos":
        return MacInstaller(runner)
    if kind == "appimage":
        return AppImageInstaller()
    raise InstallError(f"Pyggy can't update a {kind} install by itself")
