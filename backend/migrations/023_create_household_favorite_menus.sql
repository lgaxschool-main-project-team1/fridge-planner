CREATE TABLE household_favorite_menus (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
    menu_ids JSON NOT NULL,
    version BIGINT NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_household_favorite_menus_household
        FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT ck_household_favorite_menus_values
        CHECK (version > 0 AND JSON_TYPE(menu_ids) = 'ARRAY' AND JSON_LENGTH(menu_ids) <= 20)
) ENGINE=InnoDB;
