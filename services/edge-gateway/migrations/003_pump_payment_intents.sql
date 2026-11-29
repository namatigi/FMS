-- "Next sale paid by" per pump, received from the cloud as 'next_payment' commands
-- (db/migrations/012_pump_payment_intents.sql). The gateway signs sales itself, so it applies the
-- intent to the next sale ending on the pump when it stores the sale (store.ts), before signing,
-- and keeps the payment type on the sale (transactions.payment_type) for the ZRA invoice.
SET search_path = edge, public;

CREATE TABLE IF NOT EXISTS pump_payment_intents (
    id              BIGINT PRIMARY KEY,          -- cloud fms.pump_payment_intents.id
    pump_no         INTEGER NOT NULL,
    payment_type    TEXT NOT NULL CHECK (payment_type IN ('cash','card','mobile_money')),
    set_at          TIMESTAMPTZ NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    cancelled_at    TIMESTAMPTZ,
    consumed_at     TIMESTAMPTZ,
    transaction_id  BIGINT
);
CREATE INDEX IF NOT EXISTS pump_payment_intents_open_idx
    ON pump_payment_intents (pump_no, set_at DESC) WHERE consumed_at IS NULL AND cancelled_at IS NULL;

ALTER TABLE transactions ADD COLUMN IF NOT EXISTS payment_type TEXT
    CHECK (payment_type IN ('cash','card','mobile_money'));
