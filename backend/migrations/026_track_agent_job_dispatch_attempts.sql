ALTER TABLE agent_job
    ADD COLUMN dispatch_attempt_count INT UNSIGNED NOT NULL DEFAULT 0;
