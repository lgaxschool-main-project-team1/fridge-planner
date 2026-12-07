CREATE TABLE monthly_report_job (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    child_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    report_month DATE NOT NULL,
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    PRIMARY KEY (household_id, child_id, report_month),
    UNIQUE KEY uq_monthly_report_job (job_id),
    KEY ix_monthly_report_history (household_id, report_month, job_id),
    FOREIGN KEY (household_id) REFERENCES household(id),
    FOREIGN KEY (job_id) REFERENCES agent_job(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
