-- Connectivity history for the station performance ranking (uptime).
--
-- Until now the cloud only kept the last time a station's controller or edge gateway was heard from
-- (controllers.last_seen_at, edge_gateways.last_seen_at), so "how much of the last 30 days was this
-- station online" could not be answered. This records each clock hour (UTC) in which a station's
-- controller or gateway reported at least once. Uptime over a period = hours seen / hours elapsed.
--
-- Written by triggers on the last_seen_at columns that ingest already updates on every batch, so
-- every ingest path (edge, PTS direct, replays) is covered without code changes. The trigger fires
-- only when last_seen_at moves into a new hour, so it costs one small insert per station per hour.
SET search_path = fms, public;

CREATE TABLE IF NOT EXISTS station_uptime_hours (
    station_id  UUID NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    hour        TIMESTAMPTZ NOT NULL,            -- date_trunc('hour', ...) in UTC
    PRIMARY KEY (station_id, hour)
);

CREATE OR REPLACE FUNCTION record_station_seen_hour() RETURNS trigger
LANGUAGE plpgsql SET search_path = fms, public AS $$
BEGIN
  IF NEW.last_seen_at IS NOT NULL THEN
    INSERT INTO station_uptime_hours (station_id, hour)
    VALUES (NEW.station_id, date_trunc('hour', NEW.last_seen_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')
    ON CONFLICT DO NOTHING;
  END IF;
  RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS controllers_seen_hour ON controllers;
DROP TRIGGER IF EXISTS controllers_seen_hour_ins ON controllers;
CREATE TRIGGER controllers_seen_hour
    AFTER UPDATE OF last_seen_at ON controllers
    FOR EACH ROW
    WHEN (NEW.last_seen_at IS NOT NULL
          AND date_trunc('hour', NEW.last_seen_at) IS DISTINCT FROM date_trunc('hour', OLD.last_seen_at))
    EXECUTE FUNCTION record_station_seen_hour();
CREATE TRIGGER controllers_seen_hour_ins
    AFTER INSERT ON controllers
    FOR EACH ROW
    WHEN (NEW.last_seen_at IS NOT NULL)
    EXECUTE FUNCTION record_station_seen_hour();

DROP TRIGGER IF EXISTS edge_gateways_seen_hour ON edge_gateways;
DROP TRIGGER IF EXISTS edge_gateways_seen_hour_ins ON edge_gateways;
CREATE TRIGGER edge_gateways_seen_hour
    AFTER UPDATE OF last_seen_at ON edge_gateways
    FOR EACH ROW
    WHEN (NEW.last_seen_at IS NOT NULL
          AND date_trunc('hour', NEW.last_seen_at) IS DISTINCT FROM date_trunc('hour', OLD.last_seen_at))
    EXECUTE FUNCTION record_station_seen_hour();
CREATE TRIGGER edge_gateways_seen_hour_ins
    AFTER INSERT ON edge_gateways
    FOR EACH ROW
    WHEN (NEW.last_seen_at IS NOT NULL)
    EXECUTE FUNCTION record_station_seen_hour();

-- Start the history with what is known now: the hour each controller / gateway was last seen.
INSERT INTO station_uptime_hours (station_id, hour)
SELECT station_id, date_trunc('hour', last_seen_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
  FROM (SELECT station_id, last_seen_at FROM controllers WHERE last_seen_at IS NOT NULL
        UNION ALL
        SELECT station_id, last_seen_at FROM edge_gateways WHERE last_seen_at IS NOT NULL) x
ON CONFLICT DO NOTHING;
