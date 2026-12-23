"""Plaid keys and bank links: Production keys, Sandbox secrets spotted, records by person."""

from pyggy.connectors.plaid.client import Environment, PlaidClient
from pyggy.services import plaid
from pyggy.storage.repos.accounts import Connection

from .keyed_plaid import KeyedPlaid


def _factory(fake):
    return lambda creds: PlaidClient(creds, fake.transport())


def test_production_keys_pass_and_a_sandbox_secret_is_named():
    fake = KeyedPlaid()
    make = _factory(fake)
    assert plaid.check_production_keys(make, "client-1", "prod-made-up") == ""
    assert plaid.check_production_keys(make, "client-1", "sbx-made-up") == plaid.KEYS_SANDBOX_ONLY
    assert plaid.check_production_keys(make, "client-1", "nonsense") == plaid.KEYS_REFUSED
    assert "Production" in plaid.check_production_keys(make, "", "")


def test_linked_so_far_is_per_person_and_the_relink_warning():
    conns = [
        Connection("c1", "plaid", "Fernhollow Bank", person=1, environment="production"),
        Connection("c2", "plaid", "Mapleway Credit Union", person=2, environment="production"),
        Connection("c3", "plaid", "Test Bank", person=1, environment="sandbox"),
    ]
    prod = Environment.PRODUCTION
    assert [c.id for c in plaid.linked_so_far(conns, 1, prod)] == ["c1"]
    assert [c.id for c in plaid.linked_so_far(conns, 2, prod)] == ["c2"]
    warning = plaid.relink_warning(conns, 1, prod)
    assert "Fernhollow Bank" in warning and "Mapleway" not in warning
    assert "another of the 10" in warning and "Reconnect" in warning
    assert plaid.relink_warning([], 1, prod) == ""
