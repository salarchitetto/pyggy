"""Where pyggy keeps its files. Set ``PYGGY_DATA_DIR`` to override (tests, portable use)."""

from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_data_path

from pyggy import APP_NAME


def data_dir() -> Path:
    override = os.environ.get("PYGGY_DATA_DIR")
    path = Path(override) if override else user_data_path(APP_NAME, appauthor=False)
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "pyggy.db"


def salt_path() -> Path:
    return data_dir() / "pyggy.salt"
