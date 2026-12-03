CREATE TABLE household_challenge (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
    vegetable VARCHAR(100) NOT NULL,
    start_date DATE NOT NULL,
    previous_vegetables JSON NOT NULL,
    version BIGINT UNSIGNED NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    FOREIGN KEY (household_id) REFERENCES household(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
