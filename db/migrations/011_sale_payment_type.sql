-- =====================================================================
-- 011: payment type per sale.
--
-- PTS-2 sales carry no payment method. Station staff tag a sale as cash, card or mobile money
-- from the mobile app (PUT /stations/{id}/transactions/{tx_id}/payment). The tag is used:
--   - on the ZRA invoice (pmtTyCd) when the sale is fiscalised after it was tagged (pending or
--     failed sales, stations that were offline); a receipt already signed keeps its payment type;
--   - in the shift report, as the tagged mobile money and card totals next to what was declared.
-- NULL = not tagged (fiscalised with the configured default, cash).
-- =====================================================================
SET search_path = fms, public;

ALTER TABLE pump_transactions ADD COLUMN IF NOT EXISTS payment_type TEXT
    CHECK (payment_type IN ('cash','card','mobile_money'));
ALTER TABLE pump_transactions ADD COLUMN IF NOT EXISTS payment_tagged_by UUID;
ALTER TABLE pump_transactions ADD COLUMN IF NOT EXISTS payment_tagged_at TIMESTAMPTZ;
