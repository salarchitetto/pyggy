"""The built-in model's one-time download (canvas "Starting").

- One model, pinned to an exact file: its address names a fixed commit, and the file must
  match its published size and SHA-256 before Pyggy uses it.
- Size, percent and time left come from the bytes really received. Pause stops it; starting
  again picks up where it left off, also after quitting Pyggy (HTTP range requests on the
  ``.part`` file). Cancel deletes the partial file.
- This download is the only network use the assistant ever makes, and it sends nothing about
  the person: it's a plain file request. Questions never leave the computer.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

CHUNK = 1 << 20  # 1 MiB


@dataclass(frozen=True)
class ModelFile:
    name: str  # shown: "Qwen"
    label: str  # "Qwen, 4.3 GB"
    filename: str
    url: str
    size: int
    sha256: str
    memory_gb: int  # needs this much memory
    licence: str


BUILTIN_MODEL = ModelFile(
    name="Qwen",
    label="Qwen 3, 4 billion",
    filename="Qwen3-4B-Q8_0.gguf",
    url=(
        "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/"
        "bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q8_0.gguf"
    ),
    size=4_280_404_704,
    sha256="8c2f07f26af9747e41988551106f149b03eb9b5cb6df636027b6bf6278473300",
    memory_gb=8,
    licence="Apache 2.0",
)


def models_dir() -> Path:
    from pyggy.paths import data_dir

    path = data_dir() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def model_path(m: ModelFile = BUILTIN_MODEL, folder: Path | None = None) -> Path:
    return (folder or models_dir()) / m.filename


def part_path(m: ModelFile = BUILTIN_MODEL, folder: Path | None = None) -> Path:
    return (folder or models_dir()) / (m.filename + ".part")


def is_ready(m: ModelFile = BUILTIN_MODEL, folder: Path | None = None) -> bool:
    p = model_path(m, folder)
    return p.exists() and p.stat().st_size == m.size


def received(m: ModelFile = BUILTIN_MODEL, folder: Path | None = None) -> int:
    p = part_path(m, folder)
    return p.stat().st_size if p.exists() else 0


def remove(m: ModelFile = BUILTIN_MODEL, folder: Path | None = None) -> None:
    """ "Remove the download": the model and any partial file."""
    for p in (model_path(m, folder), part_path(m, folder)):
        p.unlink(missing_ok=True)


def memory_gb() -> float | None:
    """This computer's memory, for "Needs 8 GB of memory. This computer has 16 GB"."""
    try:
        if sys.platform == "win32":

            class _Status(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong),
                    ("load", ctypes.c_ulong),
                    ("total", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong),
                    ("avail_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong),
                    ("avail_virtual", ctypes.c_ulonglong),
                    ("avail_ext", ctypes.c_ulonglong),
                ]

            status = _Status()
            status.length = ctypes.sizeof(_Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined,unused-ignore]
            return float(status.total) / 1e9
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (OSError, ValueError, AttributeError):
        return None


def free_disk_gb(folder: Path | None = None) -> float:
    return shutil.disk_usage(folder or models_dir()).free / 1e9


@dataclass(frozen=True)
class Progress:
    done: int
    total: int
    per_second: float  # measured over the last few seconds

    @property
    def percent(self) -> float:
        return 100 * self.done / self.total if self.total else 0.0

    @property
    def seconds_left(self) -> float | None:
        if self.per_second <= 0:
            return None
        return (self.total - self.done) / self.per_second


class DownloadError(RuntimeError):
    pass


def download(
    m: ModelFile = BUILTIN_MODEL,
    *,
    folder: Path | None = None,
    progress: Callable[[Progress], None] | None = None,
    stop: threading.Event | None = None,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """Download (or resume) the model. True when it's complete and checked; False when
    paused by ``stop`` (the partial file stays for next time)."""
    if is_ready(m, folder):
        return True
    part = part_path(m, folder)
    have = received(m, folder)
    if have > m.size:
        part.unlink()
        have = 0
    window: list[tuple[float, int]] = [(time.monotonic(), have)]
    headers = {"Range": f"bytes={have}-"} if have else {}
    try:
        with (
            httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0), transport=transport) as http,
            http.stream("GET", m.url, headers=headers, follow_redirects=True) as r,
        ):
            if r.status_code == 200 and have:
                have = 0  # the server ignored the range: start again
                part.unlink(missing_ok=True)
            elif r.status_code not in (200, 206):
                raise DownloadError(f"The download server answered {r.status_code}.")
            with part.open("ab") as f:
                for chunk in r.iter_bytes(CHUNK):
                    if stop is not None and stop.is_set():
                        return False
                    f.write(chunk)
                    have += len(chunk)
                    now = time.monotonic()
                    window.append((now, have))
                    while len(window) > 2 and now - window[0][0] > 5:
                        window.pop(0)
                    t0, b0 = window[0]
                    rate = (have - b0) / (now - t0) if now > t0 else 0.0
                    if progress is not None:
                        progress(Progress(have, m.size, rate))
    except httpx.HTTPError as exc:
        raise DownloadError(
            "The download stopped: the connection dropped. Start it again to pick up where it "
            "left off."
        ) from exc
    if have != m.size:
        raise DownloadError(
            "The download ended early. Start it again to pick up where it left off."
        )
    if sha256_of(part) != m.sha256:
        part.unlink(missing_ok=True)
        raise DownloadError("The file didn’t match its published checksum, so it was deleted.")
    part.replace(model_path(m, folder))
    return True


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()
