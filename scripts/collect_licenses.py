"""Copy every bundled package's licence files into a ``licenses`` folder (LGPL for Qt).

Usage: python scripts/collect_licenses.py <destination folder>
"""

from __future__ import annotations

import shutil
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def collect(dest: Path) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    site = Path(sysconfig.get_paths()["purelib"])
    count = 0
    for info in sorted(site.glob("*.dist-info")):
        files = [
            p
            for pattern in ("LICENSE*", "licenses/*", "COPYING*", "NOTICE*")
            for p in info.glob(pattern)
            if p.is_file()
        ]
        if not files:
            continue
        target = dest / info.name.removesuffix(".dist-info")
        target.mkdir(exist_ok=True)
        for f in files:
            shutil.copy2(f, target / f.name)
            count += 1
    shutil.copy2(ROOT / "LICENSE", dest / "pyggy-LICENSE")
    shutil.copy2(ROOT / "packaging/LICENSES-3RDPARTY/NOTICE.md", dest / "NOTICE.md")
    return count


if __name__ == "__main__":
    print(f"{collect(Path(sys.argv[1]))} licence files copied")
