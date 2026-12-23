"""The built-in model's download: resumable, checked, and nothing about the person sent."""

import hashlib
import threading

import httpx
import pytest

from pyggy.assistant import download as dl

DATA = bytes(range(256)) * 4096  # 1 MiB
FILE = dl.ModelFile(
    "Test",
    "Test",
    "test.gguf",
    "https://example.test/test.gguf",
    len(DATA),
    hashlib.sha256(DATA).hexdigest(),
    1,
    "MIT",
)


def _server(honour_range=True, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(dict(request.headers))
        rng = request.headers.get("range")
        if rng and honour_range:
            start = int(rng.split("=")[1].rstrip("-"))
            return httpx.Response(206, content=DATA[start:])
        return httpx.Response(200, content=DATA)

    return httpx.MockTransport(handler)


def test_download_checks_and_moves_into_place(tmp_path):
    seen = []
    assert dl.download(FILE, folder=tmp_path, transport=_server(seen=seen))
    assert dl.is_ready(FILE, tmp_path) and not dl.part_path(FILE, tmp_path).exists()
    assert "cookie" not in seen[0] and "authorization" not in seen[0]  # a plain file request


def test_pause_then_resume_picks_up_where_it_left_off(tmp_path):
    stop = threading.Event()
    calls = []

    def progress(p):
        calls.append(p)
        if p.done >= len(DATA) // 4:
            stop.set()

    tiny = dl.CHUNK
    dl.CHUNK = 64 * 1024
    try:
        assert (
            dl.download(FILE, folder=tmp_path, transport=_server(), progress=progress, stop=stop)
            is False
        )
        have = dl.received(FILE, tmp_path)
        assert 0 < have < len(DATA)
        seen = []
        assert dl.download(FILE, folder=tmp_path, transport=_server(seen=seen))
        assert seen[0]["range"] == f"bytes={have}-"
    finally:
        dl.CHUNK = tiny
    assert dl.sha256_of(dl.model_path(FILE, tmp_path)) == FILE.sha256
    assert calls[-1].percent > 0


def test_server_ignoring_the_range_starts_again(tmp_path):
    dl.part_path(FILE, tmp_path).write_bytes(DATA[:1000])
    assert dl.download(FILE, folder=tmp_path, transport=_server(honour_range=False))
    assert dl.is_ready(FILE, tmp_path)


def test_a_bad_checksum_deletes_the_file(tmp_path):
    bad = dl.ModelFile(**{**FILE.__dict__, "sha256": "0" * 64})
    with pytest.raises(dl.DownloadError, match="checksum"):
        dl.download(bad, folder=tmp_path, transport=_server())
    assert not dl.part_path(bad, tmp_path).exists() and not dl.is_ready(bad, tmp_path)


def test_remove_and_the_pinned_model():
    assert dl.BUILTIN_MODEL.url.startswith("https://huggingface.co/Qwen/")
    assert "/resolve/bc640142" in dl.BUILTIN_MODEL.url  # a fixed commit, never "main"
    assert len(dl.BUILTIN_MODEL.sha256) == 64 and dl.BUILTIN_MODEL.licence == "Apache 2.0"
