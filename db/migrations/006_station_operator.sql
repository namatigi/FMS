-- =====================================================================
-- Station operators (forecourt attendants / shift supervisors) and shifts.
--
--  * New user role 'operator': scoped like 'manager' through user_station_access
--    (normally one station), but limited to operational actions: shifts, receiving
--    deliveries, acknowledging alerts. No prices, settings or other stations.
--  * fms.shifts: one open shift per station at a time. Opening and closing record
--    every nozzle's electronic totalisers (fms.shift_readings), taken automatically
--    from the latest sale or entered by the operator from the pump display.
--    Litres dispensed by totaliser vs. litres in recorded sales shows unrecorded
--    (manual-mode) dispensing per shift.
-- =====================================================================
SET search_path = fms, public;

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check
    CHECK (role IN ('platform_admin','owner','manager','operator','erb_national','erb_provincial','zra_auditor'));

CREATE TABLE shifts (
    id              BIGSERIAL PRIMARY KEY,
    station_id      UUID NOT NULL REFERENCES stations(id),
    status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
    opened_by       UUID REFERENCES users(id),
    opened_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_by       UUID REFERENCES users(id),
    closed_at       TIMESTAMPTZ,
    cash_declared   NUMERIC(14,2),            -- cash counted at close (ZMW)
    notes           TEXT,
    CHECK ((status = 'open') = (closed_at IS NULL))
);
-- At most one open shift per station.
CREATE UNIQUE INDEX shifts_one_open_idx ON shifts (station_id) WHERE status = 'open';
CREATE INDEX shifts_station_time_idx ON shifts (station_id, opened_at DESC);

CREATE TABLE shift_readings (
    shift_id        BIGINT NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL CHECK (kind IN ('open','close')),
    pump_no         INTEGER NOT NULL,
    nozzle_no       INTEGER NOT NULL,
    product_code    TEXT,
    total_volume_l  NUMERIC(16,3),            -- electronic volume totaliser
    total_amount    NUMERIC(18,2),            -- electronic amount totaliser
    source          TEXT NOT NULL CHECK (source IN ('auto','manual')),
    PRIMARY KEY (shift_id, kind, pump_no, nozzle_no)
);
