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
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="pyggy",
    console=False,
    icon=str(ROOT / "packaging/linux/pyggy.png"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="pyggy")
