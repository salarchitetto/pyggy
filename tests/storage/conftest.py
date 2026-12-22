import pytest

from pyggy.storage.db import connect
from pyggy.storage.keys import new_key


@pytest.fixture
def key():
    return new_key()


@pytest.fixture
def db(tmp_path, key):
    database = connect(tmp_path / "test.db", key)
    yield database
    database.close()
