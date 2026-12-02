CREATE TABLE meal_photo_cleanup (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    image_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    calendar_crop JSON NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (job_id),
    KEY ix_meal_photo_cleanup_created (created_at, job_id)
) ENGINE=InnoDB;
