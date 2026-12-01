"""Rate limits shared by every replica (fms.rate_limits), with a per-process fallback.

Two limiter objects stand for two replicas of a service: they share nothing in memory.
"""

from __future__ import annotations

import uuid

from django.db import Error as DbError

from fms_cloud.common import ratelimit
from fms_cloud.common.db import primary, tx
from fms_cloud.common.ratelimit import FixedWindow, TokenBucket


def _key() -> str:
    return f"test-{uuid.uuid4()}"


def _row(key: str) -> dict:
    return primary.one("SELECT * FROM fms.rate_limits WHERE key = $1", [key])


def test_fixed_window_is_one_limit_across_replicas():
    a, b = FixedWindow(3, 60, scope="t:", shared=True), FixedWindow(3, 60, scope="t:", shared=True)
    k = _key()
    assert a.allow(k) == (True, 0)
    assert b.allow(k) == (True, 0)
    assert a.allow(k) == (True, 0)
    ok, retry = b.allow(k)
    assert not ok, "the fourth request is refused, whichever replica gets it"
    assert 1 <= retry <= 61
    assert _row(f"t:{k}")["hits"] == 4


def test_fixed_window_starts_again_after_the_window():
    lim = FixedWindow(1, 60, scope="t:", shared=True)
    k = _key()
    assert lim.allow(k)[0]
    assert not lim.allow(k)[0]
    primary.execute("UPDATE fms.rate_limits SET window_start = now() - interval '61 seconds' WHERE key = $1", [f"t:{k}"])
    assert lim.allow(k) == (True, 0)
    assert _row(f"t:{k}")["hits"] == 1


def test_scopes_keep_limits_apart():
    login, v1 = FixedWindow(1, 60, scope="login:x:", shared=True), FixedWindow(1, 60, scope="v1:ip:", shared=True)
    k = _key()
    assert login.allow(k)[0] and v1.allow(k)[0], "the same IP has a separate count per limit"


def test_token_bucket_is_one_bucket_across_replicas():
    a, b = TokenBucket(1, 2, scope="t:", shared=True), TokenBucket(1, 2, scope="t:", shared=True)
    k = _key()
    assert a.take(k) == 0
    assert b.take(k) == 0
    assert a.take(k) >= 1, "the burst of 2 is used up across both replicas"
    primary.execute("UPDATE fms.rate_limits SET updated_at = updated_at - interval '2 seconds' WHERE key = $1", [f"t:{k}"])
    assert b.take(k) == 0, "refilled at 1 token per second"


def test_token_bucket_waits_for_the_missing_tokens():
    lim = TokenBucket(0.5, 1, scope="t:", shared=True)
    k = _key()
    assert lim.take(k) == 0
    assert lim.take(k) in (2, 3), "1 token at 0.5 per second"


def test_disabled_bucket_writes_nothing():
    k = _key()
    assert TokenBucket(0, 1, scope="t:", shared=True).take(k) == 0
    assert _row(f"t:{k}") is None


def test_falls_back_to_this_process_when_the_database_fails(monkeypatch):
    def broken(sql, values):
        raise DbError("database unavailable")

    monkeypatch.setattr(ratelimit, "_upsert", broken)
    lim = FixedWindow(1, 60, shared=True)
    k = _key()
    assert lim.allow(k) == (True, 0), "a database problem does not refuse requests"
    assert not lim.allow(k)[0], "the limit still holds in this process"
    bucket = TokenBucket(1, 1, shared=True)
    assert bucket.take(k) == 0
    assert bucket.take(k) >= 1


def test_a_failure_inside_a_request_transaction_leaves_it_usable(monkeypatch):
    monkeypatch.setattr(ratelimit, "_FIXED_WINDOW_SQL", "SELECT no_such_column FROM fms.rate_limits")
    lim = FixedWindow(1, 60, shared=True)
    with tx() as c:
        assert lim.allow(_key()) == (True, 0)
        assert c.scalar("SELECT 1") == 1, "the caller's transaction was not aborted"


def test_memory_store_keeps_counts_in_the_process(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_STORE", "memory")
    lim = FixedWindow(1, 60, scope="t:")
    assert not lim.shared
    k = _key()
    assert lim.allow(k)[0] and not lim.allow(k)[0]
    assert _row(f"t:{k}") is None


def test_idle_rows_are_cleaned_up(monkeypatch):
    k = _key()
    FixedWindow(5, 60, scope="t:", shared=True).allow(k)
    primary.execute("UPDATE fms.rate_limits SET updated_at = now() - interval '2 hours' WHERE key = $1", [f"t:{k}"])
    monkeypatch.setattr(ratelimit, "_last_cleanup", 0.0)
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: 10_000.0)
    FixedWindow(5, 60, scope="t:", shared=True).allow(_key())
    assert _row(f"t:{k}") is None


def test_api_limit_is_shared_by_replicas():
    """The /api/v1 middleware counts in the shared table: two middleware instances, one limit."""
    from django.test import RequestFactory

    from fms_cloud.core.middleware import V1RateLimitMiddleware

    passed = []
    first, second = (V1RateLimitMiddleware(lambda r: passed.append(r)) for _ in range(2))
    scope = f"v1-test:{uuid.uuid4()}:"
    for m in (first, second):
        m.limiter.limit, m.limiter.scope, m.limiter.shared = 2, scope, True
    rf = RequestFactory()
    assert first(rf.get("/api/v1/me")) is None
    assert second(rf.get("/api/v1/stations")) is None
    refused = first(rf.get("/api/v1/me"))
    assert refused.status_code == 429
    assert refused.headers["Retry-After"]
    assert len(passed) == 2
    assert second(rf.get("/healthz")) is None, "only /api/v1 is limited"
