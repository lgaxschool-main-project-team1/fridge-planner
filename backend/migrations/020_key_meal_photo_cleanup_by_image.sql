ALTER TABLE meal_photo_cleanup
    DROP PRIMARY KEY,
    ADD PRIMARY KEY (job_id, image_id);
