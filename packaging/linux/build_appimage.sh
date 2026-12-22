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
LIC="build/dist/pyggy/licenses"
mkdir -p "$LIC"
SITE="$(uv run python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
for d in "$SITE"/*.dist-info; do
  name="$(basename "$d" .dist-info)"
  for f in "$d"/LICENSE* "$d"/licenses/* "$d"/COPYING*; do
    [ -f "$f" ] && { mkdir -p "$LIC/$name"; cp "$f" "$LIC/$name/"; }
  done
done
cp LICENSE "$LIC/pyggy-LICENSE"
cp packaging/LICENSES-3RDPARTY/NOTICE.md "$LIC/"

echo "==> AppDir"
APPDIR="build/AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a build/dist/pyggy "$APPDIR/usr/lib/pyggy"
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
ARCH="$ARCH" "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUT.tmp"
mv -f "$OUT.tmp" "$OUT"
echo "Built $OUT"
