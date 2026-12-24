"""The signed manifest, the daily check, and what the check sends."""

import base64
import json

import pytest

from pyggy.updates import check as checker
from pyggy.updates import keys as builtin
from pyggy.updates import manifest as mf
from pyggy.updates import versions
from tests.updates.conftest import NEW, OLD, FakeGitHub, make_keys, signed


def test_versions_compare():
    assert versions.is_newer("0.6.0", "0.5.1")
    assert versions.is_newer("1.0", "0.9.9")
    assert versions.is_newer("1.0.0", "1.0rc1")
    assert not versions.is_newer("1.0.0", "1.0")
    assert not versions.is_newer("0.5.0", "0.5.1")
    assert not versions.is_valid("1.0; rm -rf")


def test_the_built_in_keys_are_real_and_a_stranger_is_refused():
    """The maintainer's two public keys are built in; anything signed by another key, or
    with no usable key at all, is never verified."""
    assert len(builtin.trusted_keys()) == 2
    assert builtin.decode_key("PLACEHOLDER-PRIMARY-ED25519-PUBLIC-KEY") is None
    k = make_keys()  # not the maintainer's
    data, sig = signed(k)
    with pytest.raises(mf.UnverifiedError):
        mf.load_verified(data, sig, builtin.trusted_keys())
    with pytest.raises(mf.UnverifiedError):
        mf.load_verified(data, sig, ())


def test_signature_must_match_a_built_in_key(keys):
    data, sig = signed(keys)
    assert mf.load_verified(data, sig, [keys.public]).version == NEW
    other = make_keys()
    with pytest.raises(mf.UnverifiedError):
        mf.load_verified(data, sig, [other.public])
    # the backup key works too, so the key can be replaced later
    assert mf.load_verified(data, sig, [other.public, keys.public]).version == NEW


def test_tampered_manifest_is_refused(keys):
    data, sig = signed(keys, files={f"pyggy-{NEW}-x86_64.AppImage": b"real"})
    raw = json.loads(data)
    raw["assets"]["appimage"]["sha256"] = "0" * 64  # swap in another file's checksum
    with pytest.raises(mf.UnverifiedError):
        mf.load_verified(mf.dump(raw), sig, [keys.public])
    with pytest.raises(mf.UnverifiedError):
        mf.load_verified(data, base64.b64encode(b"x" * 64).decode(), [keys.public])
    with pytest.raises(mf.UnverifiedError):
        mf.load_verified(data, "not base64!", [keys.public])


def test_manifest_shape_is_checked(keys):
    bad = mf.dump({"app": "pyggy", "schema": 1, "version": "1.0", "page": "http://x"})
    with pytest.raises(mf.ManifestError):
        mf.parse(bad)  # links must be https
    with pytest.raises(mf.ManifestError):
        mf.parse(b'{"app": "other", "schema": 1, "version": "1.0"}')


def test_whats_new_comes_from_the_release_notes():
    notes = """## Pyggy 1.0
Some intro text.
- New: two people can each link their own banks
- Fixed: a joint account could be counted twice
- Internal: faster startup
- New: see what you invested, month by month
- New: a fourth line that doesn't fit
"""
    assert mf.notes_from_release(notes) == [
        "New: two people can each link their own banks",
        "Fixed: a joint account could be counted twice",
        "New: see what you invested, month by month",
    ]
    assert mf.notes_from_release("- Small fixes\n- Faster") == ["Small fixes", "Faster"]


def test_build_from_checksums():
    sums = mf.read_sums(f"{'a' * 64}  Pyggy-Setup-1.0.0.exe\n{'b' * 64}  pyggy_1.0.0_amd64.deb\n")
    files = {name: (digest, 10) for name, digest in sums.items()}
    built = mf.build("1.0.0", files, notes=["New: x"])
    assert set(built["assets"]) == {"windows"}  # the .deb can't update itself
    assert built["assets"]["windows"]["url"].endswith(
        "/releases/download/v1.0.0/Pyggy-Setup-1.0.0.exe"
    )
    assert mf.parse(mf.dump(built)).asset("windows").size == 10


def test_check_sends_only_version_and_system(keys):
    data, sig = signed(keys)
    hub = FakeGitHub(data, sig)
    with checker.make_client(hub.transport, version=OLD) as client:
        result = checker.check(client, current=OLD, keys=[keys.public])
    assert result.newer and result.manifest.version == NEW
    assert len(hub.requests) == 2
    for request in hub.requests:
        assert request.method == "GET"
        assert request.url.query == b""  # nothing in the address
        assert request.content == b""
        assert request.headers["user-agent"] == f"Pyggy/{OLD} ({checker.system_name()})"
        assert "cookie" not in request.headers
        assert set(request.headers) <= {
            "host",
            "accept",
            "accept-encoding",
            "connection",
            "user-agent",
        }


def test_no_internet_is_a_quiet_failure(keys):
    hub = FakeGitHub(offline=True)
    with checker.make_client(hub.transport) as client, pytest.raises(checker.CheckError) as err:
        checker.check(client, keys=[keys.public])
    assert err.value.reason == "offline"


def test_older_or_same_version_is_never_offered(keys):
    for version in ("0.5.0", OLD):
        data, sig = signed(keys, version)
        hub = FakeGitHub(data, sig)
        with checker.make_client(hub.transport) as client:
            assert not checker.check(client, current=OLD, keys=[keys.public]).newer


def test_unsigned_manifest_from_github_is_refused(keys):
    data, _sig = signed(keys)
    hub = FakeGitHub(data, mf.sign(data, make_keys().private))  # signed by someone else
    with checker.make_client(hub.transport) as client, pytest.raises(checker.CheckError) as err:
        checker.check(client, keys=[keys.public])
    assert err.value.reason == "unverified"
