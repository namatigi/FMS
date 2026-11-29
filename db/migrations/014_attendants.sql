-- =====================================================================
-- 014: who served each sale, for takings per attendant.
--
-- The PTS-2 reports on each sale the controller user logged in at the pump (pump_transactions
-- .pts_user_id) and, when one was presented, an RFID tag / key fob (pump_transactions.tag).
-- A sale's attendant is, in this order:
--   1. the attendant holding the tag (attendant_tags.attendant_name, migration 013's tags);
--   2. the attendant set up as that PTS-2 user at the station (pts_attendants);
--   3. otherwise shown as "PTS-2 user N", or "Unidentified" when neither is reported.
-- Names are configured in the admin console; nothing here changes how sales are signed.
-- =====================================================================
SET search_path = fms, public;

ALTER TABLE attendant_tags ADD COLUMN IF NOT EXISTS attendant_name TEXT;

CREATE TABLE IF NOT EXISTS pts_attendants (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    station_id      UUID NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    pts_user_id     INTEGER NOT NULL,          -- PTS-2 controller user ID (UserId on each sale)
    name            TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (station_id, pts_user_id)
);
