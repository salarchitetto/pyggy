# PyInstaller spec: one-folder build (keeps Qt as separate shared libraries, per LGPL).
# Build with:  uv run pyinstaller --noconfirm packaging/pyggy.spec
# ruff: noqa
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).parent

hiddenimports = collect_submodules("keyring.backends") + ["sqlcipher3.dbapi2"]
datas = [
    (str(ROOT / "src/pyggy/resources"), "pyggy/resources"),
    (str(ROOT / "src/pyggy/reference_data"), "pyggy/reference_data"),
    (str(ROOT / "src/pyggy/ui/design"), "pyggy/ui/design"),
]
datas += copy_metadata("keyring")  # keyring discovers backends via entry points

# How this build is installed (pyggy.updates.install_kind): "windows" or "macos" here. Linux
# builds one folder for both the AppImage and the .deb, so their scripts write it instead.
import json
import os

_kind = os.environ.get("PYGGY_INSTALL_KIND")
if _kind:
    _marker = ROOT / "build" / "install-marker" / "pyggy-install.json"
    _marker.parent.mkdir(parents=True, exist_ok=True)
    _marker.write_text(json.dumps({"kind": _kind}))
    datas.append((str(_marker), "."))

# The built-in assistant model (the optional "builtin" extra): llama.cpp loads its shared
# libraries from llama_cpp/lib by path, so they go there; jinja2 renders the chat template.
binaries = []
try:
    import llama_cpp  # noqa: F401

    binaries += collect_dynamic_libs("llama_cpp")
    datas += collect_data_files("llama_cpp", include_py_files=False)
    hiddenimports += collect_submodules("llama_cpp") + ["jinja2"]
except ImportError:
    pass  # a build without the extra: Built in says it isn't included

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
    binaries=binaries,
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
            "LSMinimumSystemVersion": "14.0",  # what PySide6's wheels need
            "LSApplicationCategoryType": "public.app-category.finance",
            "NSHumanReadableCopyright": "MIT licensed. Not financial advice.",
        },
    )
