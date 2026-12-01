"""Common passwords are rejected on every account-creation path."""
import pytest

from mewlith import accounts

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


def test_delete_user_removes_audit_rows_naming_the_user():
    alice = accounts.create_user("alice", "correct-horse-77")
    bob = accounts.create_user("bob", "correct-horse-88")
    accounts.audit("alice", "device_sign_in", "phone")
    accounts.audit("admin", "update_user", "alice")
    accounts.audit("bob", "device_sign_in", "phone")
    accounts.delete_user(alice.id, "admin")
    rows = accounts.audit_log()
    assert not any(r["actor"] == "alice" or r["target"] == "alice" for r in rows)
    assert any(r["actor"] == "bob" for r in rows)  # other users' rows survive
    deletion = [r for r in rows if r["action"] == "delete_user"]
    assert len(deletion) == 1 and deletion[0]["target"] == "" and deletion[0]["actor"] == "admin"
    assert accounts.find_user("alice") is None


def test_delete_user_by_the_user_themselves_names_nobody():
    alice = accounts.create_user("alice", "correct-horse-77")
    accounts.delete_user(alice.id, "alice")
    rows = accounts.audit_log()
    assert not any(r["actor"] == "alice" or r["target"] == "alice" for r in rows)
    assert any(r["action"] == "delete_user" and r["actor"] == "system" for r in rows)


def test_prune_removes_old_audit_rows_but_keeps_recent_ones():
    import time

    accounts.audit("admin", "old_action", "someone")
    with accounts._db() as con:
        con.execute("UPDATE audit SET ts=? WHERE action='old_action'", (time.time() - 91 * 86400,))
    accounts.audit("admin", "recent_action", "someone")
    accounts.prune()  # default 90 days, the same window prune already used for usage/bonuses
    actions = [r["action"] for r in accounts.audit_log()]
    assert "old_action" not in actions
    assert "recent_action" in actions
