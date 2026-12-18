-- One row per signed-in app install. The session ID stands for the device; no hardware ID is stored.
CREATE TABLE auth_refresh_session (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    -- Sliding expiry: each successful refresh moves it forward.
    expires_at DATETIME(6) NOT NULL,
    revoked_at DATETIME(6) NULL,

    PRIMARY KEY (id),
    KEY ix_auth_refresh_session_user (user_id),
    KEY ix_auth_refresh_session_expires_at (expires_at),
    CONSTRAINT fk_auth_refresh_session_user
        FOREIGN KEY (user_id) REFERENCES app_user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Only SHA-256 hashes of refresh tokens are stored. A token is used once; `rotated_at`
-- marks a used token so a late retry (lost response) and a replay can be told apart.
CREATE TABLE auth_refresh_token (
    token_hash BINARY(32) NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    rotated_at DATETIME(6) NULL,

    PRIMARY KEY (token_hash),
    KEY ix_auth_refresh_token_session (session_id, rotated_at),
    CONSTRAINT fk_auth_refresh_token_session
        FOREIGN KEY (session_id) REFERENCES auth_refresh_session (id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
