"""Make and sign latest.json, the file Pyggy checks for updates. Free: Ed25519, no service.

Run on the maintainer's own computer, never in CI. See docs/releasing.md.

    # once: make the signing key (keep it offline; paste the public key into the app)
    uv run python scripts/sign_release.py new-key --out /path/outside/the/repo/pyggy-signing.pem

    # CI, for each release: the unsigned manifest next to SHA256SUMS.txt (no key involved)
    uv run python scripts/sign_release.py manifest --dir out --notes notes.md

    # each release, on your computer: check every download, then sign
    uv run python scripts/sign_release.py sign --dir ~/Downloads/pyggy-v1.0.0 \
        --key-file /path/to/pyggy-signing.pem          # or: --keyring

The private key is read from a file you choose or from the OS password store, never from the
repo. The script refuses a key file inside the repo folder.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyggy import __version__  # noqa: E402
from pyggy.updates import keys as builtin  # noqa: E402
from pyggy.updates import manifest as mf  # noqa: E402

KEYRING_SERVICE = "pyggy-release-signing"  # not the app's own "pyggy" entries
KEYRING_NAME = "ed25519"


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def inside_repo(path: Path) -> bool:
    try:
        path.resolve().relative_to(ROOT)
    except ValueError:
        return False
    return True


# -- keys --------------------------------------------------------------------------------------
def new_key(args: argparse.Namespace) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    raw = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    if args.keyring:
        import keyring

        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        keyring.set_password(KEYRING_SERVICE, KEYRING_NAME, pem.decode("ascii"))
        print(f"Saved the private key in the OS password store ({KEYRING_SERVICE}).")
    else:
        out = Path(args.out).expanduser()
        if inside_repo(out):
            fail("keep the signing key outside the repo folder")
        if out.exists():
            fail(f"{out} exists; not overwriting a key")
        passphrase = getpass.getpass("Passphrase for the key file (empty for none): ")
        if passphrase and getpass.getpass("Same passphrase again: ") != passphrase:
            fail("the two passphrases didn't match; nothing was written")
        encryption = (
            serialization.BestAvailableEncryption(passphrase.encode())
            if passphrase
            else serialization.NoEncryption()
        )
        pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(pem)
        print(f"Wrote the private key to {out} (only you can read it).")
        pub = out.with_suffix(".pub")
        if not pub.exists():  # the public half only: safe to read, share or commit
            pub.write_text(mf.public_key_of(raw) + "\n")
            print(f"Wrote the public key to {pub}.")
    print("\nPublic key (paste into src/pyggy/updates/keys.py):")
    print(mf.public_key_of(raw))


def load_private(args: argparse.Namespace) -> bytes:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if args.keyring:
        import keyring

        text = keyring.get_password(KEYRING_SERVICE, KEYRING_NAME)
        if not text:
            fail(f"no signing key in the OS password store under {KEYRING_SERVICE}")
        pem = text.encode("ascii")
        password = None
    else:
        if not args.key_file:
            fail("give --key-file PATH or --keyring")
        path = Path(args.key_file).expanduser()
        if inside_repo(path):
            fail("the signing key must not be inside the repo folder")
        pem = path.read_bytes()
        password = None
        if b"ENCRYPTED" in pem:
            password = getpass.getpass("Passphrase for the key file: ").encode()
    key = serialization.load_pem_private_key(pem, password=password)
    if not isinstance(key, Ed25519PrivateKey):
        fail("that isn't an Ed25519 key")
    return key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )


# -- the manifest ------------------------------------------------------------------------------
def files_in(folder: Path, version: str, sums: dict[str, str]) -> dict[str, tuple[str, int]]:
    """Each update file: its checksum must match SHA256SUMS.txt and the file itself."""
    found: dict[str, tuple[str, int]] = {}
    for kind, name in mf.asset_names(version).items():
        path = folder / name
        if not path.exists():
            print(f"  {kind}: {name} not found, so this system gets the download page")
            continue
        digest = mf.sha256_file(path)
        listed = sums.get(name)
        if listed is None:
            fail(f"{name} isn't in SHA256SUMS.txt")
        if listed != digest:
            fail(f"{name} doesn't match SHA256SUMS.txt: the file changed after CI built it")
        found[name] = (digest, path.stat().st_size)
        print(f"  {kind}: {name} {digest[:16]}… checked")
    return found


def read_notes(path: str | None) -> list[str]:
    if not path:
        return []
    return mf.notes_from_release(Path(path).read_text("utf-8"))


def build_manifest(args: argparse.Namespace) -> dict[str, object]:
    folder = Path(args.dir).expanduser()
    sums_file = folder / "SHA256SUMS.txt"
    if not sums_file.exists():
        fail(f"{sums_file} not found (CI attaches it to every release)")
    version = args.version or __version__
    sums = mf.read_sums(sums_file.read_text("utf-8"))
    files = files_in(folder, version, sums)
    notes = read_notes(args.notes)
    unsigned = folder / mf.UNSIGNED_NAME
    security = args.security
    if unsigned.exists() and not notes:
        earlier = json.loads(unsigned.read_text("utf-8"))
        notes = list(earlier.get("notes", []))
        security = security or bool(earlier.get("security"))
    return mf.build(version, files, notes=notes, security=security)


def manifest_cmd(args: argparse.Namespace) -> None:
    built = build_manifest(args)
    out = Path(args.dir) / mf.UNSIGNED_NAME
    out.write_bytes(mf.dump(built))
    print(f"Wrote {out} (not signed: the maintainer signs it, see docs/releasing.md)")


def sign_cmd(args: argparse.Namespace) -> None:
    folder = Path(args.dir).expanduser()
    built = build_manifest(args)
    unsigned = folder / mf.UNSIGNED_NAME
    if unsigned.exists():
        ci = json.loads(unsigned.read_text("utf-8"))
        if ci.get("assets") != built["assets"]:
            fail("the downloads don't match CI's latest.unsigned.json; check them first")
    if not built["notes"]:
        print("warning: no What's new lines (give --notes with lines starting New: or Fixed:)")
    data = mf.dump(built)
    private = load_private(args)
    public = mf.public_key_of(private)
    if public not in (builtin.PRIMARY_PUBLIC_KEY, builtin.BACKUP_PUBLIC_KEY):
        if not args.allow_unlisted_key:
            fail(
                "this key isn't one of the public keys built into Pyggy "
                "(src/pyggy/updates/keys.py), so no installed copy would accept it"
            )
        print("warning: signing with a key the app doesn't list yet")
    signature = mf.sign(data, private)
    mf.verify(data, signature, [builtin.decode_key(public) or b""])  # check before saving
    (folder / mf.MANIFEST_NAME).write_bytes(data)
    (folder / mf.SIGNATURE_NAME).write_text(signature + "\n", "ascii")
    print(f"\nSigned {folder / mf.MANIFEST_NAME} for Pyggy {built['version']}.")
    print("Upload both files to the release:")
    print(
        f"  gh release upload v{built['version']} {folder / mf.MANIFEST_NAME} "
        f"{folder / mf.SIGNATURE_NAME} --clobber"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("new-key", help="make a new signing key")
    k.add_argument("--out", help="where to write the private key (outside the repo)")
    k.add_argument("--keyring", action="store_true", help="keep it in the OS password store")
    for name in ("manifest", "sign"):
        p = sub.add_parser(name)
        p.add_argument("--dir", required=True, help="folder with the downloads and SHA256SUMS.txt")
        p.add_argument("--version", help=f"defaults to {__version__}")
        p.add_argument("--notes", help="release notes file; What's new comes from it")
        p.add_argument("--security", action="store_true", help="a security fix: no Skip")
        if name == "sign":
            p.add_argument("--key-file", help="the private key file (outside the repo)")
            p.add_argument("--keyring", action="store_true", help="read it from the OS store")
            p.add_argument("--allow-unlisted-key", action="store_true")
    args = parser.parse_args()
    if args.cmd == "new-key":
        if not args.keyring and not args.out:
            fail("give --out PATH or --keyring")
        new_key(args)
    elif args.cmd == "manifest":
        manifest_cmd(args)
    else:
        sign_cmd(args)


if __name__ == "__main__":
    main()
