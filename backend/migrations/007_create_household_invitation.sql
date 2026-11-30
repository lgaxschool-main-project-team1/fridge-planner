CREATE TABLE household_invitation (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    token_hash BINARY(32) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    accepted_at DATETIME(6) NULL,
    accepted_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,

    PRIMARY KEY (id),
    UNIQUE KEY uq_household_invitation_token_hash (token_hash),
    KEY ix_household_invitation_expires_at (expires_at),

    CONSTRAINT fk_household_invitation_household
        FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT fk_household_invitation_creator
        FOREIGN KEY (created_by) REFERENCES app_user (id),
    CONSTRAINT fk_household_invitation_acceptor
        FOREIGN KEY (accepted_by) REFERENCES app_user (id),
    CONSTRAINT ck_household_invitation_acceptance
        CHECK ((accepted_at IS NULL) = (accepted_by IS NULL)),
    CONSTRAINT ck_household_invitation_expiration
        CHECK (expires_at > created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
