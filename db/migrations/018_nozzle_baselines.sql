-- =====================================================================
-- 018: opening meter readings (totalisers) per nozzle.
--
-- Fuel dispensed without a recorded sale is found by comparing a sale's totaliser with the
-- previous one on the same nozzle. The first sale after commissioning had nothing to compare with,
-- so fuel taken before it went unnoticed. The commissioning engineer now records each nozzle's
-- opening totaliser (PUT /stations/:id/nozzle-baselines); ingest compares a sale with whichever
-- is later: the previous sale or this reading. A new reading also covers a replaced or reset meter.
-- =====================================================================
SET search_path = fms, public;

CREATE TABLE IF NOT EXISTS nozzle_baselines (
    station_id      UUID NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    pump_no         INTEGER NOT NULL,
    nozzle_no       INTEGER NOT NULL,
    total_volume_l  NUMERIC(16,3) NOT NULL CHECK (total_volume_l >= 0),
    total_amount    NUMERIC(18,2) CHECK (total_amount IS NULL OR total_amount >= 0),
    read_at         TIMESTAMPTZ NOT NULL,
    recorded_by     UUID REFERENCES users(id) ON DELETE SET NULL,
    recorded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    note            TEXT CHECK (note IS NULL OR length(note) <= 500),
    PRIMARY KEY (station_id, pump_no, nozzle_no)
);
