"""Rate limiters.

`FixedWindow` (requests per minute: /api/v1 per IP, login routes, partner API clients) and
`TokenBucket` (ingest, per gateway or controller) keep their counts in PostgreSQL
(`fms.rate_limits`, db/migrations/019_rate_limits.sql), so every replica enforces one shared limit.
Each check is one upsert on the primary.

If that upsert fails, the check falls back to a count in this process's memory: a database problem
must not turn into rejected requests, and the limit still holds per replica.
RATE_LIMIT_STORE=memory keeps the counts in memory only (as before 019).
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time

from django.db import Error as DbError
from django.db import connections, transaction

log = logging.getLogger(__name__)

_CLEANUP_EVERY_S = 600.0
_last_cleanup = 0.0
_last_warning = 0.0
_state_lock = threading.Lock()


def shared_store() -> bool:
    return os.environ.get("RATE_LIMIT_STORE", "postgres").strip().lower() != "memory"


def _upsert(sql: str, values: list) -> dict:
    """Run one rate-limit statement on the primary. Inside a request transaction it runs in a
    savepoint, so a failure here cannot abort the caller's transaction."""
    from .db import primary

    if connections["default"].in_atomic_block:
        with transaction.atomic():
            row = primary.one(sql, values)
    else:
        row = primary.one(sql, values)
    _maybe_cleanup()
    assert row is not None
    return row


def _maybe_cleanup() -> None:
    """Delete rows idle for an hour (every window and bucket is back to full by then)."""
    global _last_cleanup
    now = time.monotonic()
    with _state_lock:
        if now - _last_cleanup < _CLEANUP_EVERY_S:
            return
        _last_cleanup = now
    from .db import primary

    try:
        primary.execute("DELETE FROM fms.rate_limits WHERE updated_at < now() - interval '1 hour'")
    except Exception:  # housekeeping only
        log.warning("rate limit cleanup failed", exc_info=True)


def _fell_back(exc: Exception) -> None:
    global _last_warning
    now = time.monotonic()
    with _state_lock:
        if now - _last_warning < 60:
            return
        _last_warning = now
    log.warning("shared rate limit unavailable, counting in this process: %s", exc)


_FIXED_WINDOW_SQL = """
INSERT INTO fms.rate_limits AS r (key, window_start, hits, updated_at) VALUES ($1, now(), 1, now())
ON CONFLICT (key) DO UPDATE SET
  window_start = CASE WHEN r.window_start IS NULL OR r.window_start <= now() - make_interval(secs => $2)
                      THEN now() ELSE r.window_start END,
  hits = CASE WHEN r.window_start IS NULL OR r.window_start <= now() - make_interval(secs => $2)
              THEN 1 ELSE r.hits + 1 END,
  updated_at = now()
RETURNING hits, extract(epoch FROM r.window_start + make_interval(secs => $2) - now())::float8 AS left_s"""

# All SET expressions read the row as it was; `avail` is the bucket refilled up to now.
_AVAIL = "least($3, coalesce(r.tokens, $3) + extract(epoch FROM now() - r.updated_at)::float8 * $2)"
_TOKEN_BUCKET_SQL = f"""
INSERT INTO fms.rate_limits AS r (key, tokens, allowed, updated_at)
VALUES ($1, CASE WHEN $3 >= $4 THEN $3 - $4 ELSE $3 END, $3 >= $4, now())
ON CONFLICT (key) DO UPDATE SET
  tokens = CASE WHEN {_AVAIL} >= $4 THEN {_AVAIL} - $4 ELSE {_AVAIL} END,
  allowed = {_AVAIL} >= $4,
  updated_at = now()
RETURNING allowed, tokens"""


class FixedWindow:
    """N requests per window seconds per key. allow() -> (ok, retry_after_seconds)."""

    def __init__(self, limit: int, window_s: float = 60.0, *, scope: str = "", shared: bool | None = None) -> None:
        self.limit = limit
        self.window_s = window_s
        self.scope = scope
        self.shared = shared_store() if shared is None else shared
        self._lock = threading.Lock()
        self._hits: dict[str, tuple[float, int]] = {}

    def allow(self, key: str) -> tuple[bool, int]:
        if self.shared:
            try:
                row = _upsert(_FIXED_WINDOW_SQL, [f"{self.scope}{key}", float(self.window_s)])
            except DbError as e:  # fall back, never fail the request
                _fell_back(e)
            else:
                if row["hits"] > self.limit:
                    return False, max(1, int(row["left_s"]) + 1)
                return True, 0
        return self._allow_local(key)

    def _allow_local(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            start, n = self._hits.get(key, (now, 0))
            if now - start >= self.window_s:
                start, n = now, 0
            n += 1
            self._hits[key] = (start, n)
            if len(self._hits) > 50_000:  # bound memory: drop expired windows
                self._hits = {k: v for k, v in self._hits.items() if now - v[0] < self.window_s}
            if n > self.limit:
                return False, max(1, int(self.window_s - (now - start)) + 1)
            return True, 0


class TokenBucket:
    """rate tokens/second, burst capacity per key. take() -> seconds to wait (0 = allowed). Port of ingest-api ratelimit.ts."""

    def __init__(self, rate_per_s: float, burst: float, *, scope: str = "", shared: bool | None = None) -> None:
        self.rate = rate_per_s
        self.burst = burst
        self.scope = scope
        self.shared = shared_store() if shared is None else shared
        self._lock = threading.Lock()
        self._b: dict[str, tuple[float, float]] = {}

    def take(self, key: str, cost: float = 1) -> int:
        if self.rate <= 0:  # RATE_LIMIT_RPS=0 disables limiting
            return 0
        if self.shared:
            try:
                row = _upsert(_TOKEN_BUCKET_SQL, [f"{self.scope}{key}", float(self.rate), float(self.burst), float(cost)])
            except DbError as e:  # fall back, never fail the request
                _fell_back(e)
            else:
                if row["allowed"]:
                    return 0
                return max(1, math.ceil((cost - row["tokens"]) / self.rate))
        return self._take_local(key, cost)

    def _take_local(self, key: str, cost: float) -> int:
        now = time.monotonic()
        with self._lock:
            tokens, ts = self._b.get(key, (self.burst, now))
            tokens = min(self.burst, tokens + (now - ts) * self.rate)
            if len(self._b) > 100_000:
                self._b = {k: v for k, v in self._b.items() if now - v[1] <= 60}
            if tokens >= cost:
                self._b[key] = (tokens - cost, now)
                return 0
            self._b[key] = (tokens, now)
            return max(1, math.ceil((cost - tokens) / self.rate))
