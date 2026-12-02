"""Public response schema shared by job lookup and resume."""

from typing import Any, Literal

from pydantic import BaseModel


class JobSnapshot(BaseModel):
    job_id: str
    graph: str
    status: Literal["queued", "running", "needs_input", "completed", "failed", "expired"]
    version: int
    pending_input: dict[str, Any] | None
    result_status: str | None
    result: dict[str, Any] | None
