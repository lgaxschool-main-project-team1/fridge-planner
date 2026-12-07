CREATE TABLE challenge_vegetable_request (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    vegetable VARCHAR(100) COLLATE utf8mb4_0900_as_ci NOT NULL,
    raw_name VARCHAR(100) NOT NULL,
    submitted_at DATETIME(6) NOT NULL,
    review_status VARCHAR(16) NOT NULL DEFAULT 'pending_review',
    ingredient_id VARCHAR(191) NULL,
    rejection_reason VARCHAR(32) NULL,
    reviewer_role VARCHAR(4) NULL,
    reviewed_at DATETIME(6) NULL,
    PRIMARY KEY (household_id, vegetable),
    KEY ix_challenge_review (review_status, vegetable),
    FOREIGN KEY (household_id) REFERENCES household(id),
    CHECK (review_status IN ('pending_review', 'linked', 'rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
