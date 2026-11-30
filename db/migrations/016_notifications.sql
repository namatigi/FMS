-- =====================================================================
-- 016: alert notifications to people (email / SMS / push).
--
--   user_devices              phones registered for push (POST/DELETE /me/devices). A token belongs
--                             to one user: signing in as someone else on the same phone moves it.
--   notification_preferences  what each user wants to be told (PUT /me/notification-preferences).
--                             No row: the defaults (everything except the daily summary).
--   notification_deliveries   channels a notify job has already sent, so a retry after one channel
--                             failed does not send the others twice.
-- =====================================================================
SET search_path = fms, public;

CREATE TABLE IF NOT EXISTS user_devices (
    token           TEXT PRIMARY KEY CHECK (length(token) BETWEEN 8 AND 4096),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    platform        TEXT NOT NULL CHECK (platform IN ('ios', 'android')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS user_devices_user_idx ON user_devices (user_id);

CREATE TABLE IF NOT EXISTS notification_preferences (
    user_id         UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    critical_alerts BOOLEAN NOT NULL DEFAULT true,
    warning_alerts  BOOLEAN NOT NULL DEFAULT true,
    low_stock       BOOLEAN NOT NULL DEFAULT true,
    daily_summary   BOOLEAN NOT NULL DEFAULT false,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS notification_deliveries (
    job_id          BIGINT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    channel         TEXT NOT NULL,
    recipients      INTEGER NOT NULL DEFAULT 0,
    sent_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, channel)
);
