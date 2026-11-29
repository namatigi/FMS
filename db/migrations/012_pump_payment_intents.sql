-- =====================================================================
-- 012: "next sale paid by" per pump.
--
-- ZRA signs a sale seconds after the nozzle hangs up, too soon to tag it afterwards. While the
-- customer is fuelling, the attendant sets how the next sale on that pump is paid
-- (PUT /stations/{id}/pumps/{pump_no}/next-payment). The next sale that ends on the pump takes it
-- (pump_transactions.payment_type, migration 011) before it is signed:
--   - direct stations: applied when the sale is stored (ingest), so the fiscalise job reads it;
--   - edge stations: also sent to the gateway as a 'next_payment' command, applied when it signs.
-- One open intent per pump; a new one replaces it. It applies to a sale ending between
-- 30 s before it was set (tapped just after hang-up) and its expiry (15 min).
-- =====================================================================
SET search_path = fms, public;

CREATE TABLE IF NOT EXISTS pump_payment_intents (
    id                  BIGSERIAL PRIMARY KEY,
    station_id          UUID NOT NULL REFERENCES stations(id),
    pump_no             INTEGER NOT NULL,
    payment_type        TEXT NOT NULL CHECK (payment_type IN ('cash','card','mobile_money')),
    created_by          UUID,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at          TIMESTAMPTZ NOT NULL DEFAULT now() + interval '15 minutes',
    cancelled_at        TIMESTAMPTZ,
    consumed_at         TIMESTAMPTZ,
    pts_transaction_no  INTEGER,                 -- the sale that took it
    tx_ended_at         TIMESTAMPTZ
);
-- at most one open intent per pump
CREATE UNIQUE INDEX IF NOT EXISTS pump_payment_intents_open_idx
    ON pump_payment_intents (station_id, pump_no) WHERE consumed_at IS NULL AND cancelled_at IS NULL;

ALTER TABLE edge_commands DROP CONSTRAINT IF EXISTS edge_commands_type_check;
ALTER TABLE edge_commands ADD CONSTRAINT edge_commands_type_check
    CHECK (type IN ('set_prices','refiscalise','reload_config','reprint','next_payment'));
