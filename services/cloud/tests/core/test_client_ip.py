"""The visitor address behind our proxy: what rate limits, lockout records and audit logs use."""

from __future__ import annotations

import pytest
from django.test import RequestFactory

from fms_cloud.core.auth import client_ip


@pytest.mark.parametrize(
    "forwarded, expected",
    [
        (None, "10.0.0.9"),  # no proxy header: the connection's address
        ("41.72.1.10", "41.72.1.10"),  # a proxy that replaces the header (Railway proxy, ingress-nginx)
        ("203.0.113.7, 41.72.1.10", "41.72.1.10"),  # a proxy that appends: the visitor wrote the first
        ("203.0.113.7,41.72.1.10 ", "41.72.1.10"),
        ("203.0.113.7, ", "10.0.0.9"),  # malformed: never trust a visitor-written entry
    ],
)
def test_client_ip_is_the_entry_our_proxy_added(forwarded, expected):
    headers = {"HTTP_X_FORWARDED_FOR": forwarded} if forwarded is not None else {}
    request = RequestFactory().get("/", REMOTE_ADDR="10.0.0.9", **headers)
    assert client_ip(request) == expected


def test_a_faked_address_does_not_reach_the_login_records(core_client, db):
    # Through deploy/nginx (which appends) a visitor's own header arrives as "<theirs>, <real>".
    r = core_client.post(
        "/api/v1/auth/login",
        {"email": "spoof-check@example.org", "password": "wrong-password-1"},
        content_type="application/json",
        HTTP_X_FORWARDED_FOR="203.0.113.99, 41.72.1.20",
    )
    assert r.status_code == 401
    rows = db.query("SELECT ip FROM fms.login_attempts WHERE email = 'spoof-check@example.org'")
    assert [str(x["ip"]) for x in rows] == ["41.72.1.20"]
