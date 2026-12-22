import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_no_financial_data.py"
spec = importlib.util.spec_from_file_location("guard", SCRIPT)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def test_blocks_csv_outside_fixtures(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("statement.csv").write_text("date,amount\n")
    assert guard.check(["statement.csv"])


def test_allows_fixture_csv(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("tests/fixtures").mkdir(parents=True)
    Path("tests/fixtures/demo.csv").write_text("date,amount\n2026-01-01,1.00\n")
    assert not guard.check(["tests/fixtures/demo.csv"])


def test_flags_plaid_token(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    token = "access-production-" + "0" * 8 + "-1111-2222-3333-" + "4" * 12
    Path("config.py").write_text(f"TOKEN = '{token}'\n")
    assert any("Plaid access token" in p for p in guard.check(["config.py"]))


def test_flags_account_number(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("notes.md").write_text("acct " + "4111" * 4 + "\n")
    assert guard.check(["notes.md"])
