#!/usr/bin/env bash
# Build dist/Pyggy-<version>.dmg (drag Pyggy into Applications) from build/dist/Pyggy.app,
# and dist/Pyggy-<version>-macos.zip, the same app for app updates.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
VERSION="$(uv run python -c 'import pyggy; print(pyggy.__version__)')"
APP="build/dist/Pyggy.app"
[ -d "$APP" ] || { echo "Build the app first (pyinstaller packaging/pyggy.spec)"; exit 1; }

STAGE="build/dmg"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/Pyggy.app"
ln -s /Applications "$STAGE/Applications"
uv run python scripts/collect_licenses.py "$STAGE/Licenses" >/dev/null
cat > "$STAGE/Read me first.txt" <<TXT
Drag Pyggy onto the Applications folder.

The first time you open it, macOS may say it can't check Pyggy for malicious software,
because this free build isn't signed with a paid Apple certificate. To open it anyway:
open System Settings > Privacy & Security, scroll down, and click "Open Anyway" next to
Pyggy. You only need to do this once.

Pyggy keeps your data on this Mac. More: https://github.com/salarchitetto/pyggy
TXT

mkdir -p dist
OUT="dist/Pyggy-$VERSION.dmg"
rm -f "$OUT"
hdiutil create -volname "Pyggy $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$OUT" >/dev/null
echo "Built $OUT"

# The same app as a zip, for app updates: Pyggy unpacks it with ditto and swaps Pyggy.app.
ZIP="dist/Pyggy-$VERSION-macos.zip"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"
echo "Built $ZIP"
