CREATE TABLE kakao_login_nonce (
    nonce_hash BINARY(32) NOT NULL,
    expires_at DATETIME(6) NOT NULL,

    PRIMARY KEY (nonce_hash),
    KEY ix_kakao_login_nonce_expires_at (expires_at)
) ENGINE=InnoDB;