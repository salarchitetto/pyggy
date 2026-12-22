# Third-party notices

pyggy is MIT-licensed. Its binary builds bundle third-party components under their own licences.
The full licence texts are in the `licenses/` folder next to the executable.

## Qt for Python (PySide6, Shiboken6) and Qt: LGPL-3.0

- pyggy uses PySide6 and Qt **unmodified** and links them **dynamically**. The one-folder build
  keeps every Qt library as a separate, replaceable shared library file.
- You may replace those libraries with your own compatible build of Qt / PySide6.
- Source code for Qt for Python: https://code.qt.io/cgit/pyside/pyside-setup.git/
  and for Qt: https://download.qt.io/official_releases/qt/
- pyggy's own source code: see the project repository (MIT).

## Figtree font: SIL Open Font License 1.1

Copyright 2022 The Figtree Project Authors (https://github.com/erikdkennedy/figtree).
Bundled unmodified in `pyggy/ui/design/fonts/`; the licence text is `OFL.txt` there.

## Others

SQLCipher (BSD-style), pyqtgraph (MIT), keyring (MIT), and Python itself (PSF License).
See `licenses/` for each package's exact text.
