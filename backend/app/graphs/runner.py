"""Start/resume graphs through the job ledger.

Two stores with separate roles (team proposal, 2026-11-21):
- Job ledger (our schema, MySQL later): status, version, pending confirmation,
  allowed roles. API, screens and notifications read only this.
- LangGraph checkpoint (thread_id = job_id): internal data to continue the graph.

The ledger is the authority. Every resume is checked against the ledger
(household, role, version) before the checkpoint is touched. ``InMemoryJobLedger``
is a stand-in until R6 provides the MySQL table; the real one must do the
version check as an atomic compare-and-set.
"""

from dataclasses import dataclass, replace
from typing import Any, Literal

from langgraph.types import Command

JobStatus = Literal["running", "waiting", "approved", "rejected", "held", "failed"]

# Proposal: who may answer each wait point (server re-checks this, R6).
ALLOWED_ROLES: dict[str, frozenset[str]] = {
    "photo": frozenset({"guardian", "caregiver"}),
    "inventory_confirm": frozenset({"guardian", "caregiver"}),
    "condition_choice": frozenset({"guardian"}),
    "guardian_approval": frozenset({"guardian"}),
}

REQUIRED_ANSWER_KEYS: dict[str, str] = {
    "photo": "image_id",
    "inventory_confirm": "inventory",
    "condition_choice": "option_id",
    "guardian_approval": "approved",
}


class JobNotFound(LookupError):
    pass


class JobForbidden(PermissionError):
    pass


class JobNotWaiting(RuntimeError):
    pass


class StaleVersion(RuntimeError):
    pass


class InvalidAnswer(ValueError):
    pass


@dataclass(frozen=True)
class JobRecord:
    job_id: str
    household_id: str
    graph: str
    status: JobStatus
    version: int
    pending: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: str | None = None


class InMemoryJobLedger:
    def __init__(self) -> None:
        self._rows: dict[str, JobRecord] = {}

    def get(self, job_id: str) -> JobRecord | None:
        return self._rows.get(job_id)

    def save(self, record: JobRecord) -> JobRecord:
        self._rows[record.job_id] = record
        return record


class GraphRunner:
    def __init__(self, graph, graph_name: str, ledger: InMemoryJobLedger) -> None:
        self._graph = graph
        self._graph_name = graph_name
        self._ledger = ledger

    @staticmethod
    def _config(job_id: str) -> dict:
        return {"configurable": {"thread_id": job_id}}

    def start(self, job_id: str, household_id: str) -> JobRecord:
        existing = self._ledger.get(job_id)
        if existing is not None:
            if existing.household_id != household_id:
                raise JobForbidden(job_id)
            return existing  # idempotent start: same job id never runs twice
        record = self._ledger.save(
            JobRecord(job_id, household_id, self._graph_name, "running", version=0)
        )
        initial = {"job_id": job_id, "graph": self._graph_name, "household_id": household_id}
        return self._run(record, initial)

    def resume(
        self,
        job_id: str,
        household_id: str,
        actor_role: str,
        expected_version: int,
        answer: dict[str, Any],
    ) -> JobRecord:
        record = self._ledger.get(job_id)
        if record is None:
            raise JobNotFound(job_id)
        if record.household_id != household_id:
            raise JobForbidden(job_id)
        if record.status != "waiting" or record.pending is None:
            raise JobNotWaiting(job_id)
        if record.version != expected_version:
            raise StaleVersion(f"expected {expected_version}, current {record.version}")
        kind = record.pending["kind"]
        if actor_role not in ALLOWED_ROLES[kind]:
            raise JobForbidden(f"{actor_role} cannot answer {kind}")
        _check_answer(kind, answer)
        # Claim the job before resuming so a duplicate answer sees a new version.
        record = self._ledger.save(
            replace(record, status="running", version=record.version + 1, pending=None)
        )
        return self._run(record, Command(resume=answer))

    def _run(self, record: JobRecord, graph_input) -> JobRecord:
        try:
            out = self._graph.invoke(graph_input, self._config(record.job_id))
        except Exception as exc:
            failed = replace(
                record, status="failed", version=record.version + 1, error=type(exc).__name__
            )
            self._ledger.save(failed)
            raise
        interrupts = out.get("__interrupt__")
        if interrupts:
            updated = replace(
                record, status="waiting", version=record.version + 1, pending=interrupts[0].value
            )
        else:
            result = out["result"]
            updated = replace(
                record, status=result["status"], version=record.version + 1, result=result
            )
        return self._ledger.save(updated)


def _check_answer(kind: str, answer: dict[str, Any]) -> None:
    key = REQUIRED_ANSWER_KEYS[kind]
    if not isinstance(answer, dict) or key not in answer:
        raise InvalidAnswer(f"{kind} answer requires {key}")
    if kind == "guardian_approval" and not isinstance(answer["approved"], bool):
        raise InvalidAnswer("approved must be a boolean")
    if kind == "inventory_confirm" and not isinstance(answer["inventory"], list):
        raise InvalidAnswer("inventory must be a list")
