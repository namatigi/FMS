-- =====================================================================
-- 017: each station's ZRA VSDC device, in the database.
--
-- The cloud worker signs direct-mode sales through the station's VSDC. Until now the device came
-- from the ZRA_VSDC_DEVICES environment variable (keyed "<tpin>:<bhfId>") or the ZRA_VSDC_URL /
-- ZRA_DEVICE_SERIAL defaults, so adding a station meant redeploying the worker. A row here wins
-- over both; without one the worker falls back to them as before.
--
-- cmc_key is the device's communication key from ZRA: written by a platform admin, used by the
-- worker, never returned by the API.
-- =====================================================================
SET search_path = fms, public;

CREATE TABLE IF NOT EXISTS station_vsdc (
    station_id      UUID PRIMARY KEY REFERENCES stations(id) ON DELETE CASCADE,
    base_url        TEXT NOT NULL CHECK (base_url ~ '^https?://[^\s]+$' AND length(base_url) <= 500),
    device_serial   TEXT NOT NULL CHECK (length(device_serial) BETWEEN 1 AND 100),
    cmc_key         TEXT CHECK (cmc_key IS NULL OR length(cmc_key) BETWEEN 1 AND 500),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by      UUID REFERENCES users(id) ON DELETE SET NULL
);
