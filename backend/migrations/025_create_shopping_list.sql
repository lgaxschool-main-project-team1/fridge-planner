CREATE TABLE shopping_item (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
    plan_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    ingredient_id VARCHAR(191) COLLATE utf8mb4_0900_bin NOT NULL,
    ingredient JSON NOT NULL,
    purchased BOOLEAN NOT NULL DEFAULT FALSE,
    version INT UNSIGNED NOT NULL DEFAULT 1,
    created_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_shopping_plan_ingredient (plan_id, ingredient_id),
    KEY ix_shopping_household (household_id, created_at, id),
    FOREIGN KEY (plan_id) REFERENCES dinner_plan(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE shopping_partner_request (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
    item_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    requested_at DATETIME(6) NOT NULL,
    FOREIGN KEY (item_id) REFERENCES shopping_item(id)
) ENGINE=InnoDB;
