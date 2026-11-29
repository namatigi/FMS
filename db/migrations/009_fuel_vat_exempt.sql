-- No tax is charged at the station: pump prices are set tax-inclusive and the receipt shows tax 0.
-- Report fuel to the ZRA VSDC under VAT category D (exempt, 0%) so the signed invoice carries
-- taxable = total and VAT = 0, matching the receipt. Category stays configurable per product.
SET search_path = fms, public;

ALTER TABLE products ALTER COLUMN zra_vat_cat_cd SET DEFAULT 'D';
UPDATE products SET zra_vat_cat_cd = 'D' WHERE zra_vat_cat_cd = 'A';
