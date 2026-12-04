"""fms_create_admin: the first platform administrator of a deployment without the demo seed."""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError


def run(monkeypatch, password: str | None, **opts) -> str:
    if password is None:
        monkeypatch.delenv("FMS_ADMIN_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("FMS_ADMIN_PASSWORD", password)
    out = io.StringIO()
    call_command("fms_create_admin", stdout=out, **opts)
    return out.getvalue()


def test_creates_an_admin_who_can_sign_in_and_is_audited(monkeypatch, core_client, login, db):
    out = run(monkeypatch, "Bootstrap-Pass-2026", email="First.Admin@Example.org", name="First Admin")
    assert "created platform administrator first.admin@example.org" in out

    user = db.one("SELECT id, role, full_name, company_id, password_hash FROM fms.users WHERE email = 'first.admin@example.org'")
    assert user["role"] == "platform_admin" and user["full_name"] == "First Admin" and user["company_id"] is None
    assert user["password_hash"].startswith("scrypt$") and "Bootstrap" not in user["password_hash"]

    token = login("first.admin@example.org", "Bootstrap-Pass-2026")
    me = core_client.get("/api/v1/me", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert me.status_code == 200 and me.json()["role"] == "platform_admin"

    entry = db.one("SELECT actor_type, details FROM fms.audit_log WHERE action = 'admin.user.create' AND entity_id = $1", [user["id"]])
    assert entry["actor_type"] == "system" and entry["details"]["via"] == "fms_create_admin"
    assert "Bootstrap-Pass-2026" not in str(entry["details"])


def test_an_existing_user_is_left_unchanged(monkeypatch, db, login):
    run(monkeypatch, "Original-Pass-2026", email="keep@example.org", name="Keep Me")
    before = db.one("SELECT password_hash, full_name FROM fms.users WHERE email = 'keep@example.org'")

    out = run(monkeypatch, "Different-Pass-2026", email="KEEP@example.org", name="Someone Else")
    assert "already exists" in out and "nothing changed" in out
    assert db.one("SELECT password_hash, full_name FROM fms.users WHERE email = 'keep@example.org'") == before
    login("keep@example.org", "Original-Pass-2026")  # the old password still works


@pytest.mark.parametrize(
    "password, opts, message",
    [
        ("short-pw", {"email": "a@example.org", "name": "A"}, "10 to 200 characters"),
        ("Long-Enough-Pass", {"email": "not-an-email", "name": "A"}, "not a valid e-mail"),
        ("Long-Enough-Pass", {"email": "b@example.org", "name": "  "}, "must not be empty"),
    ],
)
def test_rejects_bad_input_without_creating_anyone(monkeypatch, db, password, opts, message):
    with pytest.raises(CommandError, match=message):
        run(monkeypatch, password, **opts)
    assert db.scalar("SELECT count(*) FROM fms.users WHERE email = $1", [opts["email"].lower()]) == 0


def test_without_a_password_or_terminal_it_explains(monkeypatch, db):
    monkeypatch.setattr("sys.stdin", io.StringIO())  # not a terminal
    with pytest.raises(CommandError, match="FMS_ADMIN_PASSWORD"):
        run(monkeypatch, None, email="c@example.org", name="C")


def test_the_entrypoint_creates_no_admin_once_any_exists(monkeypatch, db):
    # the seed has admin@fms.local; a forgotten FMS_ADMIN_* must not add another on restart
    out = run(monkeypatch, "Some-Long-Pass-2026", email="second.admin@example.org", name="Second", only_if_no_admin=True)
    assert "already exists: nothing changed" in out
    assert db.scalar("SELECT count(*)::int FROM fms.users WHERE email = 'second.admin@example.org'") == 0
