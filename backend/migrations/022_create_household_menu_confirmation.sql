CREATE TABLE household_menu_confirmation (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    menu_id VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    menu_version BIGINT NOT NULL,
    profile_version BIGINT NOT NULL,
    version BIGINT NOT NULL,
    confirmed_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    confirmed_at DATETIME(6) NOT NULL,

    PRIMARY KEY (household_id, menu_id),
    CONSTRAINT fk_household_menu_confirmation_household
        FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT fk_household_menu_confirmation_actor
        FOREIGN KEY (confirmed_by) REFERENCES app_user (id),
    CONSTRAINT ck_household_menu_confirmation_versions
        CHECK (menu_version > 0 AND profile_version >= 0 AND version > 0)
) ENGINE=InnoDB;
