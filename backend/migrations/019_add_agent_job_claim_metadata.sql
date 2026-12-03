ALTER TABLE agent_job
    ADD COLUMN claimed_by VARCHAR(255) NULL,
    ADD COLUMN claimed_task_id VARCHAR(255) NULL,
    ADD COLUMN claimed_at DATETIME(6) NULL;
