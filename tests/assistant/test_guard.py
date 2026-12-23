from decimal import Decimal as D  # noqa: N817

from pyggy.assistant import guard
from pyggy.assistant.providers import KEY_NAMES
from pyggy.storage.secrets import API_KEY_NAMES


def test_redactor_cuts_out_secrets_numbers_contacts_and_surnames():
    r = guard.Redactor(["sk-ant-verysecret-123"], {"Wren Okafor": "Wren"})
    text = (
        "Wren Okafor, key sk-ant-verysecret-123, card 4111 1111 1111 1111, "
        "wren@example.com, (555) 123-4567, spent $1,234.56 on 12/03"
    )
    out = r.text(text)
    for gone in ("Okafor", "verysecret", "4111", "example.com", "123-4567"):
        assert gone not in out
    assert out.startswith("Wren,") and "$1,234.56" in out and "12/03" in out


def test_amounts_round_only_when_asked():
    assert guard.Redactor(round_amounts=True).amount(D("1234.56")) == D(1200)
    assert guard.Redactor(round_amounts=True).amount(D("42.10")) == D("42.10")
    assert guard.Redactor().amount(D("1234.56")) == D("1234.56")
    ready = guard.to_json_ready(
        {"value": D("1250"), "shares": 3.5}, guard.Redactor(round_amounts=True)
    )
    assert ready == {"value": 1300.0, "shares": 3.5}


def test_local_may_give_views_cloud_may_not_unless_allowed():
    local = guard.system_prompt(True)
    cloud = guard.system_prompt(False)
    assert "My view:" in local and "recommend buying or selling" not in local
    assert "recommend buying or selling" in cloud
    assert "My view:" in guard.system_prompt(False, cloud_opinions=True)
    for p in (local, cloud):
        assert "never do arithmetic yourself" in " ".join(p.split())
        assert "husband" in p  # named only to forbid it


def test_cloud_key_names_are_registered_as_secrets():
    assert KEY_NAMES <= API_KEY_NAMES
