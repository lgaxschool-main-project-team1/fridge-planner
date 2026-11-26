CREATE TABLE idempotency_record (
    user_id VARCHAR(128) NOT NULL,
    household_id VARCHAR(128) NOT NULL,
    request_path VARCHAR(128) NOT NULL,
    request_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    request_hash BINARY(32) NOT NULL,
    result JSON NULL,
    created_at DATETIME(6) NOT NULL,

    PRIMARY KEY (user_id, household_id, request_path, request_key),
    KEY ix_idempotency_created_at (created_at)
) ENGINE=InnoDB
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_bin;
