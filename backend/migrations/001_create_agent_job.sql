CREATE TABLE agent_job (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    household_id VARCHAR(128) NOT NULL,
    created_by VARCHAR(128) NOT NULL,
    graph VARCHAR(32) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'queued',
    version INT UNSIGNED NOT NULL DEFAULT 1,
    schema_version INT UNSIGNED NOT NULL DEFAULT 1,
    stage VARCHAR(64) NULL,
    pending_type VARCHAR(64) NULL,
    pending_payload JSON NULL,
    accepted_input JSON NULL,
    accepted_version INT UNSIGNED NULL,
    accepted_by JSON NULL,
    accepted_at DATETIME(6) NULL,
    allowed_roles JSON NULL,
    deadline_at DATETIME(6) NULL,
    result_status VARCHAR(32) NULL,
    result JSON NULL,
    error_code VARCHAR(64) NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6) NULL,

    PRIMARY KEY (id),
    KEY ix_agent_job_household_history (household_id, created_at, id),
    CONSTRAINT chk_agent_job_status CHECK (
        status IN ('queued', 'running', 'waiting', 'resuming', 'done', 'failed', 'expired')
    )
) ENGINE=InnoDB
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_bin;
