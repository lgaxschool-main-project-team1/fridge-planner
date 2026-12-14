-- The CHECK expression contains a Korean unit and must survive a Latin-1 SQL client.
SET NAMES utf8mb4;

ALTER TABLE household_ingredient_stock
    ADD COLUMN quantity_value DECIMAL(12, 2) NULL,
    ADD COLUMN quantity_unit VARCHAR(4) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
    ADD COLUMN quantity_checked_at DATETIME(6) NULL,
    ADD COLUMN quantity_estimated BOOLEAN NOT NULL DEFAULT FALSE,
    ADD CONSTRAINT ck_ingredient_stock_quantity CHECK (
        (quantity_value IS NULL AND quantity_unit IS NULL AND quantity_checked_at IS NULL
            AND quantity_estimated = FALSE)
        OR (present = TRUE AND quantity_value IS NOT NULL AND quantity_value >= 0
            AND quantity_unit IS NOT NULL AND quantity_unit IN ('g', '개')
            AND (quantity_unit = 'g' OR quantity_value = FLOOR(quantity_value))
            AND quantity_checked_at IS NOT NULL AND quantity_estimated IN (0, 1))
    );

CREATE TABLE household_recipe_stock_use (
    plan_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    receipt JSON NOT NULL,
    confirmed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (plan_id),
    CONSTRAINT fk_recipe_stock_use_plan FOREIGN KEY (plan_id) REFERENCES dinner_plan (id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
