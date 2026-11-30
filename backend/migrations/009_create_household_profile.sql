CREATE TABLE household_profile (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    version BIGINT NOT NULL,
    profile JSON NOT NULL,
    allergies JSON NULL,
    PRIMARY KEY (household_id),
    CONSTRAINT fk_household_profile_household FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT ck_household_profile_version CHECK (version > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
