ALTER TABLE household_image
    ADD KEY ix_household_image_recovery (status, updated_at, id);
ALTER TABLE meal_photo_cleanup
    ADD KEY ix_meal_photo_cleanup_image (household_id, image_id);
