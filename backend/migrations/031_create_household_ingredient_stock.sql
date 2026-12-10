CREATE TABLE household_ingredient_stock (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    ingredient_id VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    present BOOLEAN NOT NULL,
    checked_at DATETIME(6) NOT NULL,
    version BIGINT NOT NULL,
    PRIMARY KEY (household_id, ingredient_id),
    CONSTRAINT fk_ingredient_stock_household FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT ck_ingredient_stock_present CHECK (present IN (0, 1)),
    CONSTRAINT ck_ingredient_stock_version CHECK (version > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
