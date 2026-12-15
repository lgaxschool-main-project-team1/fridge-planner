"""Public response schema shared by job lookup and resume."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

JobStatus = Literal["queued", "running", "needs_input", "completed", "failed", "expired"]
JobGraph = Literal[
    "dinner_plan", "meal_record", "school_meal", "monthly_report", "stock_scan", "stock_video"
]


class JobHistoryItem(BaseModel):
    job_id: str
    graph: str
    status: JobStatus
    version: int
    result_status: str | None
    created_at: datetime
    updated_at: datetime


class JobHistoryPage(BaseModel):
    items: list[JobHistoryItem]
    next_cursor: str | None


class JobSnapshot(BaseModel):
    job_id: str
    graph: str
    status: JobStatus
    version: int
    pending_input: dict[str, Any] | None
    result_status: str | None
    result: dict[str, Any] | None
