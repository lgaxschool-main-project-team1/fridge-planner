ALTER TABLE meal_photo_cleanup
    ADD COLUMN next_attempt_at DATETIME(6) NULL,
    ADD COLUMN available_at DATETIME(6)
        GENERATED ALWAYS AS (COALESCE(next_attempt_at, created_at)) VIRTUAL,
    ADD KEY ix_meal_photo_cleanup_available (available_at, job_id);
