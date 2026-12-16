-- A8 parent label declaration (#400): the parent read the product label at home and
-- found none of the allergens registered in profile version profile_version.
-- Used only for this dinner job; never reused for another job or profile version.
CREATE TABLE dinner_label_declaration (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    ingredient_id VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    profile_version INT UNSIGNED NOT NULL,
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    confirmed_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    confirmed_at DATETIME(6) NOT NULL,
    PRIMARY KEY (job_id, ingredient_id, profile_version),
    KEY ix_dinner_label_declaration_household (household_id),
    CONSTRAINT fk_dinner_label_declaration_job FOREIGN KEY (job_id) REFERENCES agent_job (id) ON DELETE CASCADE,
    CONSTRAINT fk_dinner_label_declaration_household FOREIGN KEY (household_id) REFERENCES household (id)
) ENGINE=InnoDB;
