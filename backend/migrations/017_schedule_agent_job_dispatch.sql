ALTER TABLE agent_job
    ADD COLUMN next_dispatch_at DATETIME(6) NULL,
    ADD KEY ix_agent_job_auto_dispatch (status, graph, updated_at);
