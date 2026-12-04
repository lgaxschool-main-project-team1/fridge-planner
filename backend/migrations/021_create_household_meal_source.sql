CREATE TABLE household_meal_source (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
    kind VARCHAR(20) NOT NULL,
    institution_name VARCHAR(100) NOT NULL,
    source_id VARCHAR(191) NOT NULL,
    version BIGINT NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_household_meal_source_household
        FOREIGN KEY (household_id) REFERENCES household(id),
    CONSTRAINT ck_household_meal_source_kind
        CHECK (kind IN ('elementary_school', 'kindergarten', 'daycare')),
    CONSTRAINT ck_household_meal_source_version CHECK (version > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
