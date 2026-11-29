-- =====================================================================
-- 013: attendant tags as a second way to set a sale's payment type.
--
-- The first way (migration 012) is the app: "next sale paid by" on a pump. Some stations would
-- rather the attendant set it at the pump with no phone: the PTS-2 reads an RFID tag / key fob the
-- attendant presents, and reports it on the sale (pump_transactions.tag). Each tag is mapped to a
-- payment type here (e.g. a "card" fob and a "mobile money" fob per attendant).
--
-- Configured per station (admin console):
--   stations.tag_payments  false (default): app only;
--                          true: app first, then the attendant tag when the app set nothing.
-- Edge stations sign sales themselves, so the mapping is also sent to the gateway as a
-- 'set_attendant_tags' command whenever it changes.
-- =====================================================================
SET search_path = fms, public;

ALTER TABLE stations ADD COLUMN IF NOT EXISTS tag_payments BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS attendant_tags (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    station_id      UUID NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    tag             TEXT NOT NULL,                 -- as the PTS-2 reports it (matched case-insensitively)
    payment_type    TEXT NOT NULL CHECK (payment_type IN ('cash','card','mobile_money')),
    label           TEXT,                          -- e.g. "Mary - card fob"
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS attendant_tags_station_tag_idx ON attendant_tags (station_id, lower(tag));

ALTER TABLE edge_commands DROP CONSTRAINT IF EXISTS edge_commands_type_check;
ALTER TABLE edge_commands ADD CONSTRAINT edge_commands_type_check
    CHECK (type IN ('set_prices','refiscalise','reload_config','reprint','next_payment','set_attendant_tags'));
