-- =====================================================================
-- Shift handover and close approval.
--
--  * shifts.previous_shift_id: the shift this one took over from ("Close and hand
--    over"): its opening totalisers are the previous shift's closing ones, so no
--    fuel falls between the two shifts.
--  * shifts.close_approval: how the person closing approved it, their password
--    (checked by the API) or biometrics (checked on their device).
-- =====================================================================
SET search_path = fms, public;

ALTER TABLE shifts ADD COLUMN IF NOT EXISTS previous_shift_id BIGINT REFERENCES shifts(id);
ALTER TABLE shifts ADD COLUMN IF NOT EXISTS close_approval TEXT;
ALTER TABLE shifts DROP CONSTRAINT IF EXISTS shifts_close_approval_check;
ALTER TABLE shifts ADD CONSTRAINT shifts_close_approval_check
    CHECK (close_approval IS NULL OR close_approval IN ('password', 'biometric'));

-- Finding the previous closed shift of a station.
CREATE INDEX IF NOT EXISTS shifts_station_closed_idx ON shifts (station_id, closed_at DESC) WHERE status = 'closed';
