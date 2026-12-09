ALTER TABLE meal_photo_cleanup
    ADD COLUMN image_type ENUM('plate_after', 'meal_schedule') NOT NULL DEFAULT 'plate_after'
    AFTER image_id;
