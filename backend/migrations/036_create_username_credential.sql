CREATE TABLE username_credential (
    username VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    password_hash VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    login_window_started_at DATETIME(6) NULL,
    login_attempt_count SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    PRIMARY KEY (username),
    UNIQUE KEY uq_username_credential_user (user_id),
    CONSTRAINT fk_username_credential_user FOREIGN KEY (user_id) REFERENCES app_user (id)
) ENGINE=InnoDB;
