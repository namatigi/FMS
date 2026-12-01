-- =====================================================================
-- 019: rate limits shared by every replica.
--
-- The cloud services counted requests in each process's memory, so a client got the limit once per
-- replica (twice with two core-api replicas) and the real limit moved with the replica count. Each
-- limited key (client IP, login route, partner API client, edge gateway, PTS controller) now has one
-- row here, updated by a single upsert per request (fms_cloud.common.ratelimit).
--
-- UNLOGGED: no WAL, so the writes are cheap and are not replicated; the counters are rebuilt from
-- zero after a crash, which only resets the current minute. Rows idle for an hour are deleted.
-- =====================================================================
SET search_path = fms, public;

CREATE UNLOGGED TABLE IF NOT EXISTS rate_limits (
    key           TEXT PRIMARY KEY,
    -- fixed window (requests per minute): window start and requests counted in it
    window_start  TIMESTAMPTZ,
    hits          INTEGER,
    -- token bucket (ingest): tokens left after the last request, and whether it was allowed
    tokens        DOUBLE PRECISION,
    allowed       BOOLEAN,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS rate_limits_updated_at ON rate_limits (updated_at);
