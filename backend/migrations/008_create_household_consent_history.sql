CREATE TABLE household_consent_history (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    version BIGINT NOT NULL,
    service_use BOOLEAN NOT NULL,
    allergy_sensitive_data BOOLEAN NOT NULL,
    product_improvement BOOLEAN NOT NULL,
    partner_display BOOLEAN NOT NULL,
    changed_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    changed_at DATETIME(6) NOT NULL,

    PRIMARY KEY (household_id, version),
    CONSTRAINT fk_household_consent_household
        FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT fk_household_consent_actor
        FOREIGN KEY (changed_by) REFERENCES app_user (id),
    CONSTRAINT ck_household_consent_version CHECK (version > 0),
    CONSTRAINT ck_household_consent_values CHECK (
        service_use IN (0, 1) AND allergy_sensitive_data IN (0, 1)
        AND product_improvement IN (0, 1) AND partner_display IN (0, 1)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
