# PyInstaller spec: one-folder build (keeps Qt as separate shared libraries, per LGPL).
# Build with:  uv run pyinstaller --noconfirm packaging/pyggy.spec
# ruff: noqa
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent

hiddenimports = collect_submodules("keyring.backends") + ["sqlcipher3.dbapi2"]
datas = [
    (str(ROOT / "src/pyggy/resources"), "pyggy/resources"),
    (str(ROOT / "src/pyggy/reference_data"), "pyggy/reference_data"),
    (str(ROOT / "src/pyggy/ui/design"), "pyggy/ui/design"),
]
datas += copy_metadata("keyring")  # keyring discovers backends via entry points

# Qt modules we never use: keeps the bundle small and avoids any web engine.
excludes = [
    "tkinter",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtQuick",
    "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtBluetooth", "PySide6.QtPositioning",
]

a = Analysis(
    [str(ROOT / "src/pyggy/__main__.py")],
    pathex=[str(ROOT / "src")],
    hiddenimports=hiddenimports,
    datas=datas,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

import sys

sys.path.insert(0, str(ROOT / "src"))
from pyggy import __version__  # noqa: E402

if sys.platform == "win32":
    NAME, ICON = "Pyggy", ROOT / "packaging/windows/pyggy.ico"
elif sys.platform == "darwin":
    NAME, ICON = "Pyggy", ROOT / "packaging/macos/pyggy.icns"
else:
    NAME, ICON = "pyggy", ROOT / "packaging/linux/pyggy.png"

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    icon=str(ICON),
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Pyggy.app",
        icon=str(ICON),
        bundle_identifier="org.pyggy.app",
        version=__version__,
        info_plist={
            "CFBundleName": "Pyggy",
            "CFBundleDisplayName": "Pyggy",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
            "LSApplicationCategoryType": "public.app-category.finance",
            "NSHumanReadableCopyright": "MIT licensed. Not financial advice.",
        },
    )
