"""App updates: check, download, verify, back up, install, check the new version, roll back.

Nothing here imports the UI. The flow, one module each:

- ``versions``: compare version numbers ("0.5.1" < "1.0").
- ``keys``: the public keys built into the app. The signing key itself is never in the repo
  or the app (see docs/releasing.md).
- ``manifest``: ``latest.json`` on the GitHub release, and its Ed25519 signature.
- ``check``: fetch and verify the manifest, sending only the app version and the system.
- ``download``: fetch an installer, check its size and SHA-256, keep it only if it matches.
- ``schedule``: once a day at most, Later = 3 days, Skip = until the next version, a security
  fix = 1 day and no Skip.
- ``install_kind``: how this copy was installed (the marker file each build writes).
- ``safety``: back up the database and check the backup opens; which keys can be read.
- ``installers``: how each system swaps the app, and how it puts the old one back.
- ``apply``: the steps in order, the helper that runs them after Pyggy closes, the check the
  new version runs on itself, and putting everything back when any step fails.
"""
