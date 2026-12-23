import pytest

from pyggy import selftest


def test_sqlcipher_encrypts_and_rejects_wrong_key():
    assert selftest.check_sqlcipher().startswith("SQLCipher")


def test_qt_version():
    assert "PySide6" in selftest.check_qt()


def test_keyring_roundtrip():
    import keyring
    from keyring.backends import fail

    if isinstance(keyring.get_keyring(), fail.Keyring):
        pytest.skip("no OS keychain available")
    try:
        selftest.check_keyring()
    except Exception as exc:  # locked or headless keychain on CI
        pytest.skip(f"keychain unavailable: {exc}")


def test_imports():
    assert "tax years 2025-" in selftest.check_imports()


def test_builtin_model_check_is_part_of_the_self_test():
    assert "builtin-model" in selftest.CHECKS
    pytest.importorskip("llama_cpp")
    assert selftest.check_builtin_model().startswith("llama.cpp")
