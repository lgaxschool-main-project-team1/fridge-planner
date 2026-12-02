CREATE TABLE dinner_plan (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    meal_date DATE NOT NULL,
    version INT UNSIGNED NOT NULL,
    approved_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    approved_at DATETIME(6) NOT NULL,
    result JSON NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_dinner_plan_source_job (source_job_id),
    KEY ix_dinner_plan_household_date (household_id, meal_date, id)
) ENGINE=InnoDB;

CREATE TABLE dinner_plan_child_job (
    plan_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    child_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    PRIMARY KEY (plan_id, child_id),
    UNIQUE KEY uq_dinner_plan_child_job (job_id),
    FOREIGN KEY (plan_id) REFERENCES dinner_plan (id),
    FOREIGN KEY (job_id) REFERENCES agent_job (id)
) ENGINE=InnoDB;

CREATE TABLE meal_record (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    child_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    meal_date DATE NOT NULL,
    revision INT UNSIGNED NOT NULL,
    record JSON NULL,
    PRIMARY KEY (household_id, child_id, meal_date)
) ENGINE=InnoDB;

CREATE TABLE meal_record_write (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    record JSON NOT NULL,
    PRIMARY KEY (job_id)
) ENGINE=InnoDB;
