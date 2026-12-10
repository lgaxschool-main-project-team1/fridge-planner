ALTER TABLE household_ingredient_stock
    ADD COLUMN quantity_estimated_at DATETIME(6) NULL;

UPDATE household_ingredient_stock
SET quantity_estimated_at = UTC_TIMESTAMP(6)
WHERE quantity_estimated = TRUE;
