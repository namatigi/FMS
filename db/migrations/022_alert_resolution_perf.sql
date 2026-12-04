-- Follow-up to 021 (alert resolution), from a review of it:
--  * resolve_cleared_alerts compared device_no with IS NOT DISTINCT FROM, which an index cannot use,
--    so each new alert scanned every earlier alert of its station and code. It now uses = for a
--    numbered device (the usual case) and IS NULL otherwise.
--  * The tank alarm lookup in ingest (open alerts of the tanks a batch read) gets a partial index on
--    unresolved alerts, so it no longer walks a tank's whole alert history every batch.
-- Ingest also re-runs the function for recent alerts every 5 minutes (fiscal worker sweep), which
-- settles pairs that two concurrent batches, or an old replica during a deploy, could miss.
SET search_path = fms, public;

CREATE INDEX IF NOT EXISTS alerts_unresolved_idx
    ON alerts (station_id, device_type, device_no, code) WHERE resolved_at IS NULL;

CREATE OR REPLACE FUNCTION resolve_cleared_alerts(ids BIGINT[]) RETURNS INT
LANGUAGE plpgsql SET search_path = fms, public AS $$
DECLARE n INT; m INT;
BEGIN
  -- 1. alerts answered by a clearing record (new ones answered by any; old ones by a new one)
  UPDATE alerts a SET resolved_at = c.at
    FROM (
      SELECT p.id, (SELECT min(x.occurred_at) FROM alerts x
                     WHERE x.station_id = p.station_id AND x.device_type = p.device_type
                       AND ((p.device_no IS NOT NULL AND x.device_no = p.device_no)
                            OR (p.device_no IS NULL AND x.device_no IS NULL))
                       AND x.code IN (p.code, regexp_replace(p.code, 'Offline$', 'Online'))
                       AND alert_cleared_code(x.code, x.data) = p.code
                       AND x.occurred_at >= p.occurred_at) AS at
        FROM (SELECT * FROM alerts WHERE id = ANY(ids)
              UNION
              -- older alerts a new clearing record answers (alerts_unresolved_idx)
              SELECT o.* FROM alerts nc
                JOIN alerts o ON o.station_id = nc.station_id AND o.device_type = nc.device_type
                             AND ((nc.device_no IS NOT NULL AND o.device_no = nc.device_no)
                                  OR (nc.device_no IS NULL AND o.device_no IS NULL))
                             AND o.code = alert_cleared_code(nc.code, nc.data)
                             AND o.resolved_at IS NULL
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
