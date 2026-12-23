#!/usr/bin/env bash
# Build dist/pyggy_<version>_amd64.deb from the PyInstaller folder that build_appimage.sh made.
# Double-clicking the .deb opens it in the Software app (Ubuntu, Debian, Mint, Pop!_OS…).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
VERSION="$(uv run python -c 'import pyggy; print(pyggy.__version__)')"
SRC="build/dist/pyggy"
[ -x "$SRC/pyggy" ] || { echo "Run packaging/linux/build_appimage.sh first"; exit 1; }

PKG="build/deb/pyggy_${VERSION}_amd64"
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" "$PKG/usr/share/applications" \
  "$PKG/usr/share/icons/hicolor/256x256/apps" "$PKG/usr/share/doc/pyggy"
cp -a "$SRC" "$PKG/opt/pyggy"
# A .deb can't update itself: Pyggy shows "Open the download page" (pyggy.updates).
MARK="$PKG/opt/pyggy/_internal"; [ -d "$MARK" ] || MARK="$PKG/opt/pyggy"
echo '{"kind": "deb"}' > "$MARK/pyggy-install.json"
ln -s /opt/pyggy/pyggy "$PKG/usr/bin/pyggy"
sed 's|^Exec=pyggy$|Exec=/opt/pyggy/pyggy|' packaging/linux/pyggy.desktop \
  > "$PKG/usr/share/applications/pyggy.desktop"
cp packaging/linux/pyggy.png "$PKG/usr/share/icons/hicolor/256x256/apps/pyggy.png"
cp LICENSE "$PKG/usr/share/doc/pyggy/copyright"
chmod -R u+rwX,go+rX,go-w "$PKG"
SIZE="$(du -sk "$PKG" | cut -f1)"

cat > "$PKG/DEBIAN/control" <<CONTROL
Package: pyggy
Version: $VERSION
Section: misc
Priority: optional
Architecture: amd64
Installed-Size: $SIZE
Depends: libc6 (>= 2.35), libegl1, libgl1, libfontconfig1, libdbus-1-3, libxkbcommon0, libxkbcommon-x11-0, libxcb-cursor0
Recommends: gnome-keyring | kwalletmanager | keepassxc
Maintainer: pyggy contributors <noreply@github.com>
Homepage: https://github.com/salarchitetto/pyggy
Description: Local-first personal finance
 pyggy brings your bank, card, brokerage and retirement accounts into one native
 window. Your data stays on this computer in an encrypted database; API keys you
 bring yourself stay in the system password store. No server, no account, no
 telemetry. Not financial advice.
CONTROL

mkdir -p dist
OUT="dist/pyggy_${VERSION}_amd64.deb"
dpkg-deb --root-owner-group --build "$PKG" "$OUT" >/dev/null
echo "Built $OUT"
