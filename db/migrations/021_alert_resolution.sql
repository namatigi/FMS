-- Alerts that clear themselves.
--
-- Until now an alert stayed "open" until someone acknowledged it, even when the controller had
-- already reported the condition gone: a pump that came back (PumpOnline after PumpOffline), or the
-- same alarm reported again with State "Cleared". A network with routine short outages piled up
-- hundreds of open alerts nobody needed to act on.
--
-- resolved_at: when the device reported the condition gone (never set by a person; acknowledging
-- is separate). Clearing records themselves are stored resolved at their own time.
-- Open = not acknowledged AND not resolved.
SET search_path = fms, public;

ALTER TABLE alerts ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;

-- Finding the record that clears an alert: same station, device and code family, at or after it.
CREATE INDEX IF NOT EXISTS alerts_device_code_time_idx ON alerts (station_id, code, device_type, device_no, occurred_at);

DROP INDEX IF EXISTS alerts_open_idx;
CREATE INDEX alerts_open_idx ON alerts (station_id, occurred_at DESC) WHERE acknowledged_at IS NULL AND resolved_at IS NULL;

-- What clears what. A clearing record is "<X>Online" (clears "<X>Offline") or any code reported
-- with State Cleared / Inactive / Normal (clears the same code). Used by ingest after every batch.
CREATE OR REPLACE FUNCTION alert_cleared_code(code TEXT, data JSONB) RETURNS TEXT
LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN code ~ 'Online$' THEN regexp_replace(code, 'Online$', 'Offline')
    WHEN lower(coalesce(data->>'State', '')) IN ('cleared', 'inactive', 'normal') THEN code
  END
$$;

-- Resolve what newly stored alerts (ingest passes the ids of each batch) settle:
--  * a clearing record resolves the earlier, still unresolved alerts of the same device it answers,
--    then is marked resolved itself (it is not a problem);
--  * a problem alert is resolved at once if a clearing record at or after it is already stored
--    (records can arrive out of order, e.g. a backlog after an outage).
-- An alert is resolved at the time of the first clearing record at or after it. Returns the count.
CREATE OR REPLACE FUNCTION resolve_cleared_alerts(ids BIGINT[]) RETURNS INT
LANGUAGE plpgsql SET search_path = fms, public AS $$
DECLARE n INT; m INT;
BEGIN
  -- 1. alerts answered by a clearing record (new ones answered by any; old ones by a new one)
  UPDATE alerts a SET resolved_at = c.at
    FROM (
      SELECT p.id, (SELECT min(x.occurred_at) FROM alerts x
                     WHERE x.station_id = p.station_id AND x.device_type = p.device_type
                       AND x.device_no IS NOT DISTINCT FROM p.device_no
                       AND x.code IN (p.code, regexp_replace(p.code, 'Offline$', 'Online'))
                       AND alert_cleared_code(x.code, x.data) = p.code
                       AND x.occurred_at >= p.occurred_at) AS at
        FROM (SELECT * FROM alerts WHERE id = ANY(ids)
              UNION
              -- older alerts a new clearing record answers (alerts_device_code_time_idx)
              SELECT o.* FROM alerts nc
                JOIN alerts o ON o.station_id = nc.station_id AND o.code = alert_cleared_code(nc.code, nc.data)
                             AND o.device_type = nc.device_type AND o.device_no IS NOT DISTINCT FROM nc.device_no
                             AND o.occurred_at <= nc.occurred_at
               WHERE nc.id = ANY(ids) AND alert_cleared_code(nc.code, nc.data) IS NOT NULL) p
       WHERE p.resolved_at IS NULL AND alert_cleared_code(p.code, p.data) IS NULL
    ) c
   WHERE a.id = c.id AND c.at IS NOT NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  -- 2. the new clearing records themselves
  UPDATE alerts SET resolved_at = occurred_at
   WHERE id = ANY(ids) AND resolved_at IS NULL AND alert_cleared_code(code, data) IS NOT NULL;
  GET DIAGNOSTICS m = ROW_COUNT;
  RETURN n + m;
END $$;

-- The alerts already stored.
SELECT resolve_cleared_alerts(ARRAY(SELECT id FROM alerts));
