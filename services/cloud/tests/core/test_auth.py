"""Port of the 'auth' describe block of services/core-api/test/api.test.ts."""

from __future__ import annotations

import time

import pytest
from conftest import PASSWORD, ST
from helpers import get, seed_telemetry, send, tokens

from fms_cloud.common.crypto import totp_at


@pytest.fixture(scope="module")
def T():
    seed_telemetry()
    return tokens()


def login(client, email: str, password: str = PASSWORD, **extra):
    return client.post("/api/v1/auth/login", {"email": email, "password": password, **extra}, content_type="application/json")


def refresh(client, token: str):
    return client.post("/api/v1/auth/refresh", {"refresh_token": token}, content_type="application/json")


def test_login_returns_contract_shape(core_client, T):
    r = login(core_client, "owner@zambezi.local")
    assert r.status_code == 200
    b = r.json()
    assert b["access_token"] and b["refresh_token"]
    assert b["expires_in"] == 900
    assert b["token_type"] == "Bearer"
    assert sorted(b["user"].keys()) == ["company_id", "email", "full_name", "id", "province_id", "role"]
    assert b["user"]["role"] == "owner"


def test_wrong_password_401_error_envelope(core_client, T):
    r = login(core_client, "owner@zambezi.local", "nope-nope")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_credentials"


def test_refresh_rotates_reuse_revokes_family_logout_revokes(core_client, T):
    first = login(core_client, "manager@zambezi.local").json()
    r1 = refresh(core_client, first["refresh_token"])
    assert r1.status_code == 200
    second = r1.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert second["user"]["email"] == "manager@zambezi.local"
    # reuse old -> 401 and family revoked
    reuse = refresh(core_client, first["refresh_token"])
    assert reuse.status_code == 401
    after_reuse = refresh(core_client, second["refresh_token"])
    assert after_reuse.status_code == 401

    fresh = login(core_client, "manager@zambezi.local").json()
    lo = send(core_client, fresh["access_token"], "POST", "/api/v1/auth/logout", {"refresh_token": fresh["refresh_token"]})
    assert lo.status_code == 200
    r2 = refresh(core_client, fresh["refresh_token"])
    assert r2.status_code == 401


def test_me(core_client, T):
    r = get(core_client, T["manager"], "/api/v1/me")
    assert r.status_code == 200
    assert r.json()["role"] == "manager"
    assert r.json()["station_ids"] == [ST["LUS"]]
    assert core_client.get("/api/v1/me").status_code == 401
    assert get(core_client, "garbage.token.here", "/api/v1/me").status_code == 401


def test_lockout_after_5_failures_within_15_min(core_client, db, T):
    c = send(
        core_client,
        T["admin"],
        "POST",
        "/api/v1/admin/users",
        {"email": "lock@test.local", "full_name": "Lock Test", "password": "SomePassword123", "role": "zra_auditor"},
    )
    assert c.status_code == 201, c.content
    for _ in range(5):
        assert login(core_client, "lock@test.local", "wrong-password").status_code == 401
    locked = login(core_client, "lock@test.local", "SomePassword123")
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "account_locked"
    n = db.scalar("SELECT count(*)::int n FROM fms.audit_log WHERE action = 'auth.login_failed' AND details->>'email' = 'lock@test.local'")
    assert n >= 5


def test_totp_mfa_enrolment_and_login(core_client, T):
    enr = send(core_client, T["erb"], "POST", "/api/v1/auth/mfa/enroll")
    assert enr.status_code == 200
    secret, url = enr.json()["secret"], enr.json()["otpauth_url"]
    assert url.startswith("otpauth://totp/")
    now = int(time.time())
    wrong = "111111" if totp_at(secret, now) == "000000" else "000000"
    assert send(core_client, T["erb"], "POST", "/api/v1/auth/mfa/verify", {"code": wrong}).status_code == 400
    assert send(core_client, T["erb"], "POST", "/api/v1/auth/mfa/verify", {"code": totp_at(secret, now)}).status_code == 200
    no_code = login(core_client, "erb@erb.local")
    assert no_code.status_code == 401
    assert no_code.json()["error"]["code"] == "mfa_required"
    ok = login(core_client, "erb@erb.local", PASSWORD, totp_code=totp_at(secret, int(time.time())))
    assert ok.status_code == 200
    assert send(core_client, T["erb"], "POST", "/api/v1/auth/mfa/disable", {"code": totp_at(secret, int(time.time()))}).status_code == 200
    assert login(core_client, "erb@erb.local").status_code == 200
    # owners cannot enrol
    assert send(core_client, T["owner"], "POST", "/api/v1/auth/mfa/enroll").status_code == 403


# A 1x1 PNG.
PNG_1PX = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def test_profile_picture_set_read_and_remove(core_client, T):
    tok = T["manager"]
    send(core_client, tok, "DELETE", "/api/v1/me/avatar")
    assert get(core_client, tok, "/api/v1/me").json()["avatar_version"] is None
    assert get(core_client, tok, "/api/v1/me/avatar").status_code == 404

    r = send(core_client, tok, "PUT", "/api/v1/me/avatar", {"data": f"data:image/png;base64,{PNG_1PX}"})
    assert r.status_code == 200, r.content
    version = r.json()["avatar_version"]
    assert isinstance(version, int)

    img = get(core_client, tok, "/api/v1/me/avatar")
    assert img.status_code == 200
    assert img["Content-Type"] == "image/png"
    assert img.content.startswith(b"\x89PNG")
    assert "private" in img["Cache-Control"]
    assert get(core_client, tok, "/api/v1/me").json()["avatar_version"] == version
    # Each user sees only their own picture.
    send(core_client, T["owner"], "DELETE", "/api/v1/me/avatar")
    assert get(core_client, T["owner"], "/api/v1/me/avatar").status_code == 404

    assert send(core_client, tok, "DELETE", "/api/v1/me/avatar").status_code == 200
    assert get(core_client, tok, "/api/v1/me/avatar").status_code == 404
    assert core_client.get("/api/v1/me/avatar").status_code == 401


def test_profile_picture_rejects_non_images_and_large_files(core_client, T):
    import base64

    tok = T["manager"]
    bad = send(core_client, tok, "PUT", "/api/v1/me/avatar", {"data": base64.b64encode(b"<svg onload=alert(1)>").decode()})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "unsupported_type"
    assert send(core_client, tok, "PUT", "/api/v1/me/avatar", {"data": "not base64 !!"}).status_code in (400, 422)
    over = base64.b64encode(b"\xff\xd8\xff" + b"0" * (700 * 1024)).decode()  # fits the 1 MB body limit
    r = send(core_client, tok, "PUT", "/api/v1/me/avatar", {"data": over})
    assert r.status_code == 400 and r.json()["error"]["code"] == "too_large"
    huge = base64.b64encode(b"\xff\xd8\xff" + b"0" * (1024 * 1024)).decode()  # over the body limit
    r = send(core_client, tok, "PUT", "/api/v1/me/avatar", {"data": huge})
    assert r.status_code == 413 and r.json()["error"]["code"] == "too_large"


def test_push_devices_register_move_and_remove(core_client, T, db):
    token = "ExponentPushToken[test-device-move-1]"

    def owner_of():
        return db.query(
            "SELECT u.email::text AS email FROM fms.user_devices d JOIN fms.users u ON u.id = d.user_id WHERE d.token = $1", [token]
        )

    try:
        r = send(core_client, T["manager"], "POST", "/api/v1/me/devices", {"platform": "android", "token": token})
        assert r.status_code == 204, r.content
        assert send(core_client, T["manager"], "POST", "/api/v1/me/devices", {"platform": "android", "token": token}).status_code == 204, (
            "idempotent"
        )
        assert owner_of() == [{"email": "manager@zambezi.local"}]
        # Same phone, another sign-in: the token moves.
        assert send(core_client, T["owner"], "POST", "/api/v1/me/devices", {"platform": "ios", "token": token}).status_code == 204
        assert owner_of() == [{"email": "owner@zambezi.local"}]
        # Only the token's own user can remove it.
        assert send(core_client, T["manager"], "DELETE", f"/api/v1/me/devices/{token}").status_code == 204
        assert len(owner_of()) == 1
        assert send(core_client, T["owner"], "DELETE", f"/api/v1/me/devices/{token}").status_code == 204
        assert owner_of() == []
        assert send(core_client, T["owner"], "POST", "/api/v1/me/devices", {"platform": "windows", "token": token}).status_code == 400
        assert (
            core_client.post("/api/v1/me/devices", {"platform": "ios", "token": token}, content_type="application/json").status_code == 401
        )
    finally:
        db.execute("DELETE FROM fms.user_devices WHERE token = $1", [token])


def test_notification_preferences_default_and_update(core_client, T, db):
    tok = T["manager"]
    db.execute("DELETE FROM fms.notification_preferences WHERE user_id = (SELECT id FROM fms.users WHERE email = 'manager@zambezi.local')")
    defaults = {"critical_alerts": True, "warning_alerts": True, "low_stock": True, "daily_summary": False}
    assert get(core_client, tok, "/api/v1/me/notification-preferences").json() == defaults
    want = {"critical_alerts": True, "warning_alerts": False, "low_stock": False, "daily_summary": True}
    r = send(core_client, tok, "PUT", "/api/v1/me/notification-preferences", want)
    assert r.status_code == 200, r.content
    assert r.json() == want
    assert get(core_client, tok, "/api/v1/me/notification-preferences").json() == want
    assert get(core_client, T["owner"], "/api/v1/me/notification-preferences").json() == defaults, "per user"
    assert send(core_client, tok, "PUT", "/api/v1/me/notification-preferences", defaults).json() == defaults
