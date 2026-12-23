#!/usr/bin/env bash
# Build dist/pyggy-<version>-x86_64.AppImage from a PyInstaller one-folder build.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
VERSION="$(uv run python -c 'import pyggy; print(pyggy.__version__)')"
ARCH="$(uname -m)"
TOOLS="${XDG_CACHE_HOME:-$HOME/.cache}/pyggy-build"
APPIMAGETOOL="$TOOLS/appimagetool-$ARCH.AppImage"

echo "==> PyInstaller (one-folder)"
uv run pyinstaller --noconfirm --clean --distpath build/dist --workpath build/work packaging/pyggy.spec

echo "==> Self-test of the frozen build"
build/dist/pyggy/pyggy --self-test

echo "==> Third-party licences (PySide6/Qt are LGPL-3.0)"
uv run python scripts/collect_licenses.py build/dist/pyggy/licenses

echo "==> AppDir"
APPDIR="build/AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a build/dist/pyggy "$APPDIR/usr/lib/pyggy"
# How this copy is installed, for app updates (pyggy.updates.install_kind).
MARK="$APPDIR/usr/lib/pyggy/_internal"; [ -d "$MARK" ] || MARK="$APPDIR/usr/lib/pyggy"
echo '{"kind": "appimage"}' > "$MARK/pyggy-install.json"
cp packaging/linux/AppRun "$APPDIR/AppRun"
cp packaging/linux/pyggy.desktop "$APPDIR/pyggy.desktop"
cp packaging/linux/pyggy.desktop "$APPDIR/usr/share/applications/"
cp packaging/linux/pyggy.png "$APPDIR/pyggy.png"
cp packaging/linux/pyggy.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/"

if [ ! -x "$APPIMAGETOOL" ]; then
  echo "==> Downloading appimagetool to $TOOLS"
  mkdir -p "$TOOLS"
  curl -fL -o "$APPIMAGETOOL" \
    "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-$ARCH.AppImage"
  chmod +x "$APPIMAGETOOL"
fi

echo "==> AppImage"
mkdir -p dist
OUT="dist/pyggy-$VERSION-$ARCH.AppImage"
# Build to a temp name and rename: works even while an older copy is running.
rm -f "$OUT.tmp"
APPIMAGE_EXTRACT_AND_RUN=1 ARCH="$ARCH" "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUT.tmp"
mv -f "$OUT.tmp" "$OUT"
echo "Built $OUT"
