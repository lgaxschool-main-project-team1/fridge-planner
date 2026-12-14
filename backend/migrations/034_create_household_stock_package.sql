CREATE TABLE household_stock_package (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    ingredient_id VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    package_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    barcode VARCHAR(14) CHARACTER SET ascii COLLATE ascii_bin NULL,
    report_number VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NULL,
    label_kind ENUM('use_by', 'sell_by') NULL,
    label_date DATE NULL,
    version BIGINT NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    -- Set when the parent saves the ingredient as "없어요". The UUID stays so an old
    -- retry cannot recreate the package; its label is cleared at the same time.
    ended_at DATETIME(6) NULL,
    PRIMARY KEY (household_id, ingredient_id, package_id),
    CONSTRAINT fk_stock_package_stock FOREIGN KEY (household_id, ingredient_id)
        REFERENCES household_ingredient_stock (household_id, ingredient_id),
    CONSTRAINT ck_stock_package_label CHECK ((label_kind IS NULL) = (label_date IS NULL)),
    CONSTRAINT ck_stock_package_version CHECK (version > 0),
    CONSTRAINT ck_stock_package_ended_label CHECK (ended_at IS NULL OR label_kind IS NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
