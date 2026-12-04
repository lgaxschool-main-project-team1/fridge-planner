"""Where a ``running`` job may restart after its Worker died (#102, R2 side).

R6's recovery command reads the ledger row, confirms the Worker execution has
ended, then asks this function where the job can safely restart. R6 alone
changes the ledger (``status='running' AND version=?``); this module only reads
the ledger fields it is given and the LangGraph checkpoint.

Decision table (agreed on #102, LangGraph 1.2 behaviour checked there):

* first start (no accepted response):
  no checkpoint -> ``queued``; any checkpoint -> ``manual`` (re-sending the
  input would re-run the first nodes, e.g. the one-shot candidate Tool).
* after an accepted response (``version == accepted_version + 2``):
  the checkpoint waits on exactly the ledger's question -> ``resuming``
  (the stored response is applied once); graph B ``confirm_meal`` with no
  checkpoint -> ``resuming`` (#192: the Worker creates it on the first answer);
  anything else -> ``manual`` (re-applying the old answer could answer the
  next question, e.g. approve A9).

``manual`` never changes the ledger by itself; an operator decides (R6 ``--fail``).
"""

import json
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from app.graphs.registry import build_graph

RecoveryAction = Literal["queued", "resuming", "manual"]
RecoveryReason = Literal[
    "not_started",
    "pending_matches",
    "meal_no_checkpoint",
    "not_running",
    "unknown_graph",
    "ledger_inconsistent",
    "version_moved",
    "checkpoint_after_start",
    "checkpoint_missing",
    "checkpoint_advanced",
]


_B1_SERVER_FIELDS = ("child_id", "plan_id")


class RecoveryPoint(TypedDict):
    action: RecoveryAction
    reason: RecoveryReason


@dataclass(frozen=True)
class RunningJob:
    """The ``agent_job`` fields R6 reads for one recovery decision."""

    job_id: str
    graph: str
    status: str
    version: int
    accepted_input: dict[str, Any] | None
    accepted_version: int | None
    pending_type: str | None
    pending_payload: dict[str, Any] | None


def _point(action: RecoveryAction, reason: RecoveryReason) -> RecoveryPoint:
    return {"action": action, "reason": reason}


def _plain(value: Any) -> Any:
    """Compare as the ledger stores it: JSON (tuples -> lists, sorted keys)."""
    return json.loads(json.dumps(value, sort_keys=True, allow_nan=False))


def recovery_point(job: RunningJob, *, checkpointer: Any) -> RecoveryPoint:
    """Return where ``job`` may restart; read-only for ledger and checkpoint."""
    if job.status != "running":
        return _point("manual", "not_running")
    try:
        # Compiling does not call Tools, so recovery needs no Tool factory.
        graph = build_graph(job.graph, None, checkpointer=checkpointer)
    except ValueError:
        return _point("manual", "unknown_graph")
    state = graph.get_state({"configurable": {"thread_id": job.job_id}})
    has_checkpoint = bool(state.values) or bool(state.next)

    if job.accepted_input is None:
        if job.accepted_version is not None:
            return _point("manual", "ledger_inconsistent")
        if has_checkpoint:
            return _point("manual", "checkpoint_after_start")
        return _point("queued", "not_started")

    # Accepted (+1) then claimed (+1): no other save happened since the answer.
    if job.accepted_version is None or job.version != job.accepted_version + 2:
        return _point("manual", "version_moved")
    if not job.pending_type:
        return _point("manual", "ledger_inconsistent")
    if not has_checkpoint:
        if job.graph == "meal_record" and job.pending_type == "confirm_meal":
            return _point("resuming", "meal_no_checkpoint")
        return _point("manual", "checkpoint_missing")

    waiting = [interrupt.value for task in state.tasks for interrupt in task.interrupts]
    payload = dict(job.pending_payload or {})
    if job.graph == "meal_record" and job.pending_type == "confirm_meal":
        # R6 creates B1 with the A approval (#192) and adds the child and plan IDs
        # that graph B keeps in its input, not in the question.
        for key in _B1_SERVER_FIELDS:
            payload.pop(key, None)
    expected = {"kind": job.pending_type, **payload}
    try:
        matches = len(waiting) == 1 and _plain(waiting[0]) == _plain(expected)
    except (TypeError, ValueError):
        matches = False
    if matches:
        return _point("resuming", "pending_matches")
    return _point("manual", "checkpoint_advanced")
