-- No tax is charged at the station (pump prices are tax-inclusive): fuel goes to the ZRA VSDC under
-- VAT category D (exempt, 0%), matching the cloud (db/migrations/009_fuel_vat_exempt.sql).
SET search_path = edge, public;

ALTER TABLE fuel_grades ALTER COLUMN vat_category SET DEFAULT 'D';
ALTER TABLE fuel_grades ALTER COLUMN vat_rate_pct SET DEFAULT 0;
UPDATE fuel_grades SET vat_category = 'D', vat_rate_pct = 0 WHERE vat_category = 'A' AND vat_rate_pct = 16;
