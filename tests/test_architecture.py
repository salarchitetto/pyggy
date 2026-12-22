"""finance_core must stay free of UI, storage and network imports."""

import ast
from pathlib import Path

FORBIDDEN = {
    "pyggy",
    "PySide6",
    "pyqtgraph",
    "sqlite3",
    "sqlcipher3",
    "keyring",
    "socket",
    "http",
    "urllib",
    "ssl",
    "requests",
    "httpx",
}
CORE = Path(__file__).resolve().parents[1] / "src" / "finance_core"


def test_finance_core_has_no_forbidden_imports():
    offenders = []
    for path in CORE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            offenders += [f"{path.name}: {n}" for n in names if n.split(".")[0] in FORBIDDEN]
    assert not offenders, offenders
