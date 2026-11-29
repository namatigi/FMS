-- =====================================================================
-- Non-cash payments declared at shift close.
--
-- PTS-2 sales carry no payment method, so at close the operator declares the mobile
-- money and card totals (from the MoMo statement and card terminal report) next to the
-- cash counted. Expected cash = sales - mobile money - card; the shift's difference is
-- (cash + mobile money + card) - recorded sales.
-- =====================================================================
SET search_path = fms, public;

ALTER TABLE shifts ADD COLUMN IF NOT EXISTS mobile_money_declared NUMERIC(14,2);
ALTER TABLE shifts ADD COLUMN IF NOT EXISTS card_declared NUMERIC(14,2);
ALTER TABLE shifts DROP CONSTRAINT IF EXISTS shifts_noncash_check;
ALTER TABLE shifts ADD CONSTRAINT shifts_noncash_check
    CHECK (coalesce(mobile_money_declared, 0) >= 0 AND coalesce(card_declared, 0) >= 0);
