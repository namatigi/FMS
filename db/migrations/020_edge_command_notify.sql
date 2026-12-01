-- =====================================================================
-- 020: wake waiting gateways when a command is queued.
--
-- Commands used to reach a station only in the reply to its next upload, up to the 30 s heartbeat
-- when the station is quiet. Gateways now also keep one long poll open
-- (GET /ingest/v1/edge/commands?wait=25). This trigger tells the ingest processes, through
-- LISTEN fms_edge_commands, which station has a new command, so the waiting request answers at once,
-- whichever code path queued it (prices, reprints, admin).
-- =====================================================================
SET search_path = fms, public;

CREATE OR REPLACE FUNCTION notify_edge_command() RETURNS trigger
LANGUAGE plpgsql SET search_path = fms, public AS $$
BEGIN
    PERFORM pg_notify('fms_edge_commands', NEW.station_id::text);
    RETURN NULL;
END $$;

DROP TRIGGER IF EXISTS edge_commands_notify ON edge_commands;
CREATE TRIGGER edge_commands_notify AFTER INSERT ON edge_commands
    FOR EACH ROW EXECUTE FUNCTION notify_edge_command();
