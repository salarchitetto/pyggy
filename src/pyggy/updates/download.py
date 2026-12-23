"""Download an update and keep it only if it's exactly the file the signed manifest names."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

import httpx

from pyggy.updates.manifest import Asset, sha256_file

log = logging.getLogger(__name__)
SPACE_MARGIN = 50 * 1024 * 1024  # leave room for everything else on the disk
DISK_FULL = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}


class DownloadError(RuntimeError):
    """``reason``: offline (cut off or no internet), unsafe (not the real file), disk (no
    room, or couldn't save) or cancelled."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def free_bytes(folder: Path) -> int:
    return shutil.disk_usage(folder).free


def _remove(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


def matches(path: Path, asset: Asset) -> bool:
    try:
        return path.stat().st_size == asset.size and sha256_file(path) == asset.sha256
    except OSError:
        return False


def download(
    client: httpx.Client,
    asset: Asset,
    folder: Path,
    *,
    name: str | None = None,
    progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    space: Callable[[Path], int] = free_bytes,
    opener: Callable[[Path], BinaryIO] = lambda p: p.open("wb"),
) -> Path:
    """Save ``asset`` in ``folder`` and return its path. Raises DownloadError; a failed or
    tampered download is always deleted."""
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / (name or asset.name)
    if matches(final, asset):  # downloaded ahead of time
        return final
    _remove(final)
    if space(folder) < asset.size + SPACE_MARGIN:
        raise DownloadError("disk", "not enough free space for the download")
    partial = final.with_name(final.name + ".partial")
    _remove(partial)
    digest = hashlib.sha256()
    received = 0
    try:
        with client.stream("GET", asset.url) as response:
            if response.status_code >= 400:
                raise DownloadError("offline", f"download returned HTTP {response.status_code}")
            with opener(partial) as out:
                for chunk in response.iter_bytes(256 * 1024):
                    if cancelled is not None and cancelled():
                        raise DownloadError("cancelled", "download cancelled")
                    received += len(chunk)
                    if received > asset.size:
                        raise DownloadError("unsafe", "the download is bigger than expected")
                    digest.update(chunk)
                    out.write(chunk)
                    if progress is not None:
                        progress(received, asset.size)
    except DownloadError:
        _remove(partial)
        raise
    except httpx.HTTPError as exc:
        _remove(partial)
        raise DownloadError("offline", f"the download stopped ({type(exc).__name__})") from exc
    except OSError as exc:
        _remove(partial)
        reason = "disk"
        raise DownloadError(
            reason,
            "the disk is full" if exc.errno in DISK_FULL else f"couldn't save the download: {exc}",
        ) from exc
    if received < asset.size:
        _remove(partial)
        raise DownloadError("offline", "the download stopped before the end")
    if digest.hexdigest() != asset.sha256:
        _remove(partial)
        log.warning("update download failed its checksum; deleted")
        raise DownloadError("unsafe", "the download doesn't match the signed checksum")
    os.replace(partial, final)
    return final
