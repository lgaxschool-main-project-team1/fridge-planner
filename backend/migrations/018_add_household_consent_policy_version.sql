ALTER TABLE household_consent_history
    ADD COLUMN policy_version VARCHAR(64) NULL,
    ADD CONSTRAINT ck_household_consent_service_use CHECK (
        policy_version IS NULL OR service_use = 1 OR (
            allergy_sensitive_data = 0 AND product_improvement = 0 AND partner_display = 0
        )
    );
