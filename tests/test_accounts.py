"""Common passwords are rejected on every account-creation path."""
import pytest

from automoto import accounts

COMMON = ["password1234", "qwerty123456", "letmein12345", "admin1234567"]


@pytest.mark.parametrize("pw", COMMON)
def test_create_user_rejects_common_passwords(pw):
    assert accounts.is_common_password(pw)
    with pytest.raises(accounts.AccountError, match="too common"):
        accounts.create_user("alice", pw)


@pytest.mark.parametrize("pw", COMMON)
def test_signup_rejects_common_passwords(pw):
    accounts.set_settings("test", signup="open")
    with pytest.raises(accounts.AccountError, match="too common"):
        accounts.signup("alice", pw)


def test_create_user_still_accepts_a_strong_password():
    u = accounts.create_user("alice", "correct-horse-77")
    assert u.username == "alice"
