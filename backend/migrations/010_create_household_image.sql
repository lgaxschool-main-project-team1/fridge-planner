CREATE TABLE household_image (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    uploaded_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    image_type VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    original_object_key VARCHAR(512) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    finalized_object_key VARCHAR(512) CHARACTER SET ascii COLLATE ascii_bin NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,

    PRIMARY KEY (id),
    UNIQUE KEY uq_household_image_original_key (original_object_key),
    UNIQUE KEY uq_household_image_finalized_key (finalized_object_key),
    KEY ix_household_image_household (household_id, created_at),
    KEY ix_household_image_cleanup (status, updated_at),

    CONSTRAINT fk_household_image_household
        FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT fk_household_image_uploader
        FOREIGN KEY (uploaded_by) REFERENCES app_user (id),
    CONSTRAINT ck_household_image_type
        CHECK (image_type IN ('fridge', 'plate_after', 'meal_schedule')),
    CONSTRAINT ck_household_image_status
        CHECK (status IN ('uploading', 'upload_failed', 'stored', 'finalizing', 'finalized', 'deleting', 'deleted')),
    CONSTRAINT ck_household_image_finalized
        CHECK (status <> 'finalized' OR (
            image_type = 'plate_after' AND finalized_object_key IS NOT NULL
        ))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
