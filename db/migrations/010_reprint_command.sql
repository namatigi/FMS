-- =====================================================================
-- 010: 'reprint' edge command.
--
-- A signed fiscal receipt can be reprinted on the station's receipt printer from the portal or
-- the mobile app (a customer lost it, the paper jammed). The cloud queues a 'reprint' command for
-- the station's edge gateway, which reprints its locally signed receipt and acks the outcome.
-- Reprints are only useful while the customer is there, so they expire after 15 minutes
-- (set per row by core-api), not the default 7 days.
-- =====================================================================
SET search_path = fms, public;

ALTER TABLE edge_commands DROP CONSTRAINT IF EXISTS edge_commands_type_check;
ALTER TABLE edge_commands ADD CONSTRAINT edge_commands_type_check
    CHECK (type IN ('set_prices','refiscalise','reload_config','reprint'));

-- Latest reprint of a receipt (receipts list / receipt view).
CREATE INDEX IF NOT EXISTS edge_commands_reprint_idx
    ON edge_commands (station_id, (command->>'invoice_no'), created_at DESC) WHERE type = 'reprint';
