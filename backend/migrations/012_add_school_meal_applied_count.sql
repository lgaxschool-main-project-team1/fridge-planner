ALTER TABLE school_meal_save
    ADD COLUMN applied_count SMALLINT UNSIGNED NOT NULL DEFAULT 0 AFTER payload_hash;
