"""Start/resume graphs through the job ledger.

Two stores with separate roles (docs/contracts/state.md section 3):
- Job ledger (our schema, MySQL later): status, version, pending confirmation,
  allowed roles. API, screens and notifications read only this.
- LangGraph checkpoint (thread_id = job_id): internal data to continue the graph.

The ledger is the authority. Every resume is checked against the ledger
(household, role, answer shape) and then claimed with an atomic
compare-and-set on status and version; only the caller that wins the claim
touches the checkpoint. ``InMemoryJobLedger`` is a stand-in until R6 provides
the MySQL table, where the same rule becomes a conditional UPDATE.
"""

import copy
import math
import threading
from dataclasses import dataclass, replace
from numbers import Integral, Real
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

# Proposal: upper bound for one inventory quantity (any unit). Keeps values
# inside what the checkpoint serializer and MySQL can store (64-bit).
MAX_QUANTITY = 1_000_000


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
    accepted_input: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: str | None = None


def _snapshot(record: JobRecord) -> JobRecord:
    """Copy nested data so callers never share mutable state with the ledger."""
    return replace(
        record,
        pending=copy.deepcopy(record.pending),
        accepted_input=copy.deepcopy(record.accepted_input),
        result=copy.deepcopy(record.result),
    )


class InMemoryJobLedger:
    """Thread-safe stand-in for the MySQL ``agent_job`` table."""

    def __init__(self) -> None:
        self._rows: dict[str, JobRecord] = {}
        self._lock = threading.Lock()

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            row = self._rows.get(job_id)
            return _snapshot(row) if row else None

    def create_if_absent(self, record: JobRecord) -> tuple[JobRecord, bool]:
        """Insert unless the id exists. Returns (stored record, created)."""
        with self._lock:
            existing = self._rows.get(record.job_id)
            if existing is not None:
                return _snapshot(existing), False
            self._rows[record.job_id] = _snapshot(record)
            return _snapshot(record), True

    def claim_waiting(
        self, job_id: str, household_id: str, expected_version: int, answer: dict[str, Any]
    ) -> JobRecord | None:
        """Atomically move waiting@expected_version to running. None if lost."""
        with self._lock:
            row = self._rows.get(job_id)
            if (
                row is None
                or row.household_id != household_id
                or row.status != "waiting"
                or row.version != expected_version
            ):
                return None
            claimed = replace(
                row,
                status="running",
                version=row.version + 1,
                accepted_input=copy.deepcopy(answer),
            )
            self._rows[job_id] = claimed
            return _snapshot(claimed)

    def update_if_version(self, record: JobRecord, expected_version: int) -> JobRecord:
        """Save only if the stored version still matches (no lost updates)."""
        with self._lock:
            row = self._rows.get(record.job_id)
            if row is None or row.version != expected_version:
                raise StaleVersion(f"{record.job_id} changed while running")
            self._rows[record.job_id] = _snapshot(record)
            return _snapshot(record)


class GraphRunner:
    def __init__(self, graph, graph_name: str, ledger: InMemoryJobLedger) -> None:
        self._graph = graph
        self._graph_name = graph_name
        self._ledger = ledger

    @staticmethod
    def _config(job_id: str) -> dict:
        return {"configurable": {"thread_id": job_id}}

    def start(self, job_id: str, household_id: str) -> JobRecord:
        record, created = self._ledger.create_if_absent(
            JobRecord(job_id, household_id, self._graph_name, "running", version=0)
        )
        if record.household_id != household_id:
            raise JobForbidden(job_id)
        if not created:
            return record  # idempotent start: only the first caller runs the graph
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
        # Validate before claiming so a bad answer can be resent at the same version.
        _check_answer(kind, answer)
        claimed = self._ledger.claim_waiting(job_id, household_id, expected_version, answer)
        if claimed is None:
            raise StaleVersion(f"{job_id}@{expected_version} was already answered")
        return self._run(claimed, Command(resume=claimed.accepted_input))

    def _run(self, record: JobRecord, graph_input) -> JobRecord:
        try:
            out = self._graph.invoke(graph_input, self._config(record.job_id))
        except Exception as exc:
            failed = replace(
                record, status="failed", version=record.version + 1, error=type(exc).__name__
            )
            self._ledger.update_if_version(failed, record.version)
            raise
        interrupts = out.get("__interrupt__")
        if interrupts:
            updated = replace(
                record,
                status="waiting",
                version=record.version + 1,
                pending=interrupts[0].value,
                accepted_input=None,
            )
        else:
            result = out["result"]
            updated = replace(
                record,
                status=result["status"],
                version=record.version + 1,
                pending=None,
                accepted_input=None,
                result=result,
            )
        return self._ledger.update_if_version(updated, record.version)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _is_quantity(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    if isinstance(value, Integral):
        # Compare as int: converting huge ints to float raises OverflowError.
        return 0 <= value <= MAX_QUANTITY
    return math.isfinite(value) and 0 <= value <= MAX_QUANTITY


def _check_inventory_item(item: Any) -> None:
    if not isinstance(item, dict):
        raise InvalidAnswer("inventory items must be objects")
    if not _is_text(item.get("name")):
        raise InvalidAnswer("inventory item requires a name")
    # Unknown quantity stays null; it is never treated as 0.
    if "value" not in item or not _is_quantity(item["value"]):
        raise InvalidAnswer(f"inventory item value must be 0..{MAX_QUANTITY} or null")
    if "unit" not in item or not (item["unit"] is None or _is_text(item["unit"])):
        raise InvalidAnswer("inventory item unit must be text or null")
    if not isinstance(item.get("confirmed"), bool):
        raise InvalidAnswer("inventory item confirmed must be a boolean")


def _check_answer(kind: str, answer: dict[str, Any]) -> None:
    key = REQUIRED_ANSWER_KEYS[kind]
    if not isinstance(answer, dict) or key not in answer:
        raise InvalidAnswer(f"{kind} answer requires {key}")
    if kind == "photo" and not _is_text(answer["image_id"]):
        raise InvalidAnswer("image_id must be a non-empty string")
    if kind == "guardian_approval" and not isinstance(answer["approved"], bool):
        raise InvalidAnswer("approved must be a boolean")
    if kind == "inventory_confirm":
        if not isinstance(answer["inventory"], list):
            raise InvalidAnswer("inventory must be a list")
        for item in answer["inventory"]:
            _check_inventory_item(item)
