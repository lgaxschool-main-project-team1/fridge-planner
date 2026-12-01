CREATE TABLE school_meal (
    household_id VARCHAR(128) NOT NULL,
    source_id VARCHAR(191) NOT NULL,
    meal_date DATE NOT NULL,
    meal VARCHAR(32) NOT NULL,
    items JSON NOT NULL,
    confirmed_empty BOOLEAN NOT NULL,
    confirming_job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    confirmed_at DATETIME(6) NOT NULL,

    PRIMARY KEY (household_id, source_id, meal_date, meal)
) ENGINE=InnoDB
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_bin;

CREATE TABLE school_meal_save (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    payload_hash BINARY(32) NOT NULL,
    saved_at DATETIME(6) NOT NULL,

    PRIMARY KEY (job_id)
) ENGINE=InnoDB;