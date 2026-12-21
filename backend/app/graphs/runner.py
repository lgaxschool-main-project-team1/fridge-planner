"""Start/resume graphs through the job ledger.

Two stores with separate roles (docs/contracts/state.md section 3):
- Job ledger (our schema, MySQL later): status, version, pending confirmation,
  allowed roles. API, screens and notifications read only this.
- LangGraph checkpoint (thread_id = job_id): internal data to continue the graph.

The ledger is the authority. Every resume is checked against the ledger
(household, role, answer shape) and then claimed with an atomic
compare-and-set on status and version; only the caller that wins the claim
touches the checkpoint. Every later save is also conditional on the expected
status and version, so an expired job is never overwritten.
``InMemoryJobLedger`` is a stand-in until R6 provides the MySQL table, where
the same rules become conditional INSERT/UPDATE statements.

Status flow (docs/contracts/state.md section 5, agreed 2026-11-21):
queued -> running -> waiting -> resuming -> running -> done | failed,
waiting | resuming -> expired. ``done`` carries ``result_status``
(approved | rejected | held). Graph B's B2/B5 waits come after ``ate: true``,
so their deadline ends ``done(approved)`` with the dinner recorded
(``close_on_deadline``, state.md section 5, #87).
"""

import copy
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from langgraph.types import Command

from app.graphs.graph_b import DEADLINE_DONE_KINDS, deadline_record, meal_record_result
from app.graphs.graph_c import schedule_answer_rows

JobStatus = Literal["queued", "running", "waiting", "resuming", "done", "failed", "expired"]
ResultStatus = Literal["approved", "rejected", "held", "substitute"]
logger = logging.getLogger(__name__)

EXPIRABLE: frozenset[str] = frozenset({"waiting", "resuming"})

# Proposal: who may answer each wait point (server re-checks this, R6).
# Names follow docs/contracts/state.md section 6. ``member`` rights are still
# open (section 9 item 4), so only ``parent`` may answer, except graph B's meal
# check and plate photo (2026-11-27 R2 decision for R5, #87). Approval, allergy
# changes and the taste record stay parent-only.
ALLOWED_ROLES: dict[str, frozenset[str]] = {
    "choose_menu": frozenset({"parent"}),
    "choose_sides": frozenset({"parent"}),
    "choose_substitute": frozenset({"parent"}),
    "approve_substitute": frozenset({"parent"}),
    "submit_fridge_image": frozenset({"parent"}),
    "confirm_ingredients": frozenset({"parent"}),
    "choose_alternative": frozenset({"parent"}),
    "resolve_ingredients": frozenset({"parent"}),
    "approve_plan": frozenset({"parent"}),
    "submit_schedule_image": frozenset({"parent"}),
    "confirm_schedule_cells": frozenset({"parent"}),
    "confirm_meal": frozenset({"parent", "member"}),
    "submit_plate_image": frozenset({"parent", "member"}),
    "confirm_taste": frozenset({"parent"}),
}

REQUIRED_ANSWER_KEYS: dict[str, str] = {
    "choose_sides": "menu_ids",
    "choose_substitute": "accepted",
    "approve_substitute": "approved",
    "submit_fridge_image": "image_id",
    "confirm_ingredients": "items",
    "choose_alternative": "option_id",
    "resolve_ingredients": "items",
    "approve_plan": "approved",
    "submit_schedule_image": "image_id",
    "confirm_schedule_cells": "cells",
    "confirm_meal": "ate",
    "submit_plate_image": "image_id",
    "confirm_taste": "tasted_knowingly",
}

# A8 ``resolve_ingredients`` answers (state.md section 6, R3/R6 #60). Each pending
# item lists its ``allowed`` answers; "allergy unknown" never allows
# ``label_checked_ok``. A label check needs the current product and its proof,
# which the server (R6) verifies; who and when are added by the server.
RESOLUTIONS = frozenset({"label_checked_ok", "exclude", "unresolved"})
LABEL_PROOF_KEYS = ("product_id", "proof_id")
# Added by the server to every accepted answer; clients must not send them.
SERVER_KEYS = frozenset({"confirmed_by", "confirmed_at"})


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
    accepted_by: dict[str, Any] | None = None
    accepted_at: str | None = None
    result_status: ResultStatus | None = None
    result: dict[str, Any] | None = None
    error: str | None = None


def _snapshot(record: JobRecord) -> JobRecord:
    """Copy nested data so callers never share mutable state with the ledger."""
    return replace(
        record,
        pending=copy.deepcopy(record.pending),
        accepted_input=copy.deepcopy(record.accepted_input),
        accepted_by=copy.deepcopy(record.accepted_by),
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
        """Atomically move waiting@expected_version to resuming. None if lost."""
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
                status="resuming",
                version=row.version + 1,
                accepted_input=copy.deepcopy(answer),
                accepted_by=copy.deepcopy(answer.get("confirmed_by")),
                accepted_at=answer.get("confirmed_at"),
            )
            self._rows[job_id] = claimed
            return _snapshot(claimed)

    def update_if(
        self, record: JobRecord, expected_status: str, expected_version: int
    ) -> JobRecord:
        """Save only if status and version still match (no lost updates)."""
        with self._lock:
            row = self._rows.get(record.job_id)
            if row is None or row.status != expected_status or row.version != expected_version:
                raise StaleVersion(f"{record.job_id} changed from {expected_status}")
            self._rows[record.job_id] = _snapshot(record)
            return _snapshot(record)

    def expire(self, job_id: str, expected_version: int) -> JobRecord | None:
        """Expire a waiting/resuming job (deadline, schema change). None if not applied."""
        with self._lock:
            row = self._rows.get(job_id)
            if row is None or row.status not in EXPIRABLE or row.version != expected_version:
                return None
            expired = replace(row, status="expired", version=row.version + 1, accepted_input=None)
            self._rows[job_id] = expired
            return _snapshot(expired)

    def finish_waiting(
        self,
        job_id: str,
        expected_version: int,
        pending_kinds: frozenset[str],
        commit: Callable[[], dict[str, Any]],
    ) -> JobRecord | None:
        """waiting@expected_version (one of ``pending_kinds``) -> done, in one step.

        Stand-in for one MySQL transaction (state.md section 5, B2/B5): the
        conditional UPDATE and ``commit()`` (the record write) succeed together.
        None, and ``commit`` is not called, when an answer or another
        transition got there first. If ``commit`` raises, nothing changes.
        """
        with self._lock:
            row = self._rows.get(job_id)
            if (
                row is None
                or row.status != "waiting"
                or row.version != expected_version
                or (row.pending or {}).get("kind") not in pending_kinds
            ):
                return None
            result = commit()
            done = replace(
                row,
                status="done",
                version=row.version + 1,
                pending=None,
                accepted_input=None,
                result_status=result["status"],
                result=copy.deepcopy(result),
            )
            self._rows[job_id] = done
            return _snapshot(done)


class GraphRunner:
    def __init__(
        self,
        graph,
        graph_name: str,
        ledger: InMemoryJobLedger,
        clock: Callable[[], str] | None = None,
    ) -> None:
        self._graph = graph
        self._graph_name = graph_name
        self._ledger = ledger
        self._clock = clock or (lambda: datetime.now(UTC).isoformat())

    @staticmethod
    def _config(job_id: str) -> dict:
        return {"configurable": {"thread_id": job_id}}

    def start(
        self, job_id: str, household_id: str, inputs: dict[str, Any] | None = None
    ) -> JobRecord:
        record, created = self._ledger.create_if_absent(
            JobRecord(job_id, household_id, self._graph_name, "queued", version=0)
        )
        if record.household_id != household_id:
            raise JobForbidden(job_id)
        if not created:
            return record  # idempotent start: only the first caller runs the graph
        # Graph inputs first: the identity fields always come from the ledger.
        initial = {
            **copy.deepcopy(inputs or {}),
            "job_id": job_id,
            "graph": self._graph_name,
            "household_id": household_id,
        }
        return self._run(record, initial)

    def resume(
        self,
        job_id: str,
        household_id: str,
        actor_role: str,
        expected_version: int,
        answer: dict[str, Any],
        actor_id: str | None = None,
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
        # Validate before claiming so a bad answer can be resent at the same version.
        validate_answer(record.pending, answer, actor_role=actor_role, actor_id=actor_id)
        confirmed = {
            **answer,
            "confirmed_by": {"role": actor_role, "id": actor_id},
            "confirmed_at": self._clock(),
        }
        claimed = self._ledger.claim_waiting(job_id, household_id, expected_version, confirmed)
        if claimed is None:
            raise StaleVersion(f"{job_id}@{expected_version} was already answered")
        return self._run(claimed, Command(resume=claimed.accepted_input))

    def close_on_deadline(
        self,
        job_id: str,
        expected_version: int,
        save_meal_record: Callable[[dict[str, Any], str], dict[str, Any]],
        cleanup_plate_image: Callable[[str, dict[str, float] | None], Any] | None = None,
    ) -> JobRecord | None:
        """Graph B, B2/B5 deadline passed: record the eaten dinner, end done(approved).

        Called by R6's expiry job (#101). This method and the in-memory ledger do
        not look at the clock: the ledger's conditional UPDATE must check
        ``deadline_at <= now`` (UTC) in the same transaction as the record write.
        Production expiry uses ``expire_waiting_meal`` to queue cleanup in MySQL.
        Other waits are not handled here (they use ``ledger.expire``), and None
        means nothing changed: an answer was claimed first or the job moved on.
        The optional ``cleanup_plate_image`` callback runs after commit for
        callers of this helper. Its failure is logged.
        """
        if self._graph_name != "meal_record":
            raise ValueError(f"{self._graph_name} has no deadline record")
        record = self._ledger.get(job_id)
        if record is None:
            raise JobNotFound(job_id)
        kind = (record.pending or {}).get("kind")
        if record.status != "waiting" or kind not in DEADLINE_DONE_KINDS:
            return None
        values = self._graph.get_state(self._config(job_id)).values
        out = deadline_record(kind, values)

        def commit() -> dict[str, Any]:
            saved = save_meal_record(out["record"], job_id)
            return meal_record_result(saved, out["plate_state"], None, deadline_passed=True)

        done = self._ledger.finish_waiting(job_id, expected_version, DEADLINE_DONE_KINDS, commit)
        if done is not None and out["plate_image_id"] and cleanup_plate_image is not None:
            try:
                cleanup_plate_image(out["plate_image_id"], out["calendar_crop"])
            except Exception as exc:
                logger.warning("Plate image cleanup deferred (%s)", type(exc).__name__)
        return done

    def _run(self, record: JobRecord, graph_input) -> JobRecord:
        # The worker takes over the job: queued/resuming -> running.
        record = self._ledger.update_if(
            replace(record, status="running", version=record.version + 1),
            record.status,
            record.version,
        )
        try:
            out = self._graph.invoke(graph_input, self._config(record.job_id))
        except Exception as exc:
            failed = replace(
                record, status="failed", version=record.version + 1, error=type(exc).__name__
            )
            self._ledger.update_if(failed, "running", record.version)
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
                status="done",
                version=record.version + 1,
                pending=None,
                accepted_input=None,
                result_status=result["status"],
                result=result,
            )
        return self._ledger.update_if(updated, "running", record.version)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _check_resolutions(items: Any, pending: dict[str, Any]) -> None:
    """A8: one answer per asked ingredient, only among that item's ``allowed``."""
    if not isinstance(items, list) or not items:
        raise InvalidAnswer("items must be a non-empty list")
    allowed = {item["ingredient_id"]: set(item["allowed"]) for item in pending.get("items", [])}
    # The product whose label the parent was shown (R3 #186). Waits saved before
    # R3 sent ``product_id`` have no key here and keep the older check only.
    shown_products = {
        item["ingredient_id"]: check["product_id"]
        for item in pending.get("items", [])
        for check in item.get("checks") or []
        if check.get("type") == "label_unchecked" and "product_id" in check
    }
    seen = set()
    for res in items:
        if not isinstance(res, dict) or not _is_text(res.get("ingredient_id")):
            raise InvalidAnswer("each item requires an ingredient_id")
        resolution = res.get("resolution")
        if not isinstance(resolution, str) or resolution not in RESOLUTIONS:
            raise InvalidAnswer("resolution must be label_checked_ok, exclude or unresolved")
        if resolution not in allowed.get(res["ingredient_id"], set()):
            raise InvalidAnswer("resolution is not allowed for this ingredient")
        if resolution == "label_checked_ok":
            if res.get("basis") != "product_label":
                raise InvalidAnswer("label_checked_ok needs basis: product_label")
            if not all(_is_text(res.get(key)) for key in LABEL_PROOF_KEYS):
                raise InvalidAnswer("label_checked_ok needs product_id and proof_id")
            shown = shown_products.get(res["ingredient_id"], res["product_id"])
            if res["product_id"] != shown:
                # Checked a different product than the one on screen: let the
                # parent answer again at the same version instead of holding.
                raise InvalidAnswer("product_id must be the product shown for this ingredient")
            if "label_hash" in res and not _is_text(res["label_hash"]):
                raise InvalidAnswer("label_hash must be a non-empty string")
        seen.add(res["ingredient_id"])
    if seen != set(allowed) or len(seen) != len(items):
        raise InvalidAnswer("items must answer each asked ingredient exactly once")


def _check_menu_choice(answer: dict[str, Any], pending: dict[str, Any]) -> None:
    """A4: choose a candidate, cannot cook, or request a new list."""
    if "refresh" in answer:
        mode = answer["refresh"]
        if answer.keys() != {"refresh"} or mode not in ("stock", "next", "restore"):
            raise InvalidAnswer("invalid candidate refresh")
        if mode == "next" and pending.get("refresh_exhausted"):
            raise InvalidAnswer("no unseen candidates remain")
        if mode == "restore" and (
            not pending.get("refresh_exhausted") or pending.get("refresh_restored")
        ):
            raise InvalidAnswer("initial candidate list cannot be restored now")
        return
    has_candidate = "candidate_id" in answer
    has_cannot_cook = "cannot_cook" in answer
    if has_candidate == has_cannot_cook:
        raise InvalidAnswer("choose_menu needs exactly one of candidate_id or cannot_cook")
    if "include_sides" in answer and (
        not has_candidate
        or pending.get("side_selection") is not True
        or not isinstance(answer["include_sides"], bool)
    ):
        raise InvalidAnswer("side selection must be offered with a candidate")
    if has_cannot_cook:
        if answer["cannot_cook"] is not True:
            raise InvalidAnswer("cannot_cook must be true")
        return
    offered = {option["candidate_id"] for option in pending.get("options", [])}
    candidate_id = answer["candidate_id"]
    if not _is_text(candidate_id) or candidate_id not in offered:
        raise InvalidAnswer("candidate_id must be an offered candidate id")


# Answers stored as confirmation records with who/when (docs/04 section 3).
CONFIRMER_REQUIRED = frozenset(
    {"resolve_ingredients", "confirm_ingredients", "confirm_schedule_cells"}
)


def validate_answer(
    pending: Mapping[str, Any],
    answer: Any,
    *,
    actor_role: str,
    actor_id: str | None = None,
) -> None:
    """Check one answer to a waiting job before it is claimed (R6 #98 resume API).

    ``pending`` is the wait point as the graph raised it: ``{"kind": pending_type,
    **pending_payload}``, always built from the **stored** ledger row, never from
    the request. A client-sent kind may only be compared against it, and the same
    stored ``pending_type`` goes to ``accept_job_response``; otherwise a member
    could name a member kind against a parent-only wait. The same rules run in
    ``GraphRunner.resume`` and in the
    MySQL resume API right before ``accept_job_response``, so a bad answer is
    rejected without using up the version and can be resent.

    Raises ``JobForbidden`` when ``actor_role`` may not answer this kind
    (``ALLOWED_ROLES``) and ``InvalidAnswer`` for anything else: unknown kind,
    missing or wrong-typed keys, choices that were not offered, client-sent
    ``confirmed_by``/``confirmed_at``, or a missing confirmer ID where a
    confirmation record is stored. The caller still checks the household,
    current membership, status, version and deadline. Returns None when valid.
    """
    if not isinstance(pending, Mapping):
        raise InvalidAnswer("pending must be an object with a kind")
    kind = pending.get("kind")
    if not isinstance(kind, str) or kind not in ALLOWED_ROLES:
        raise InvalidAnswer(f"unknown confirmation kind: {kind!r}")
    if actor_role not in ALLOWED_ROLES[kind]:
        raise JobForbidden(f"{actor_role} cannot answer {kind}")
    _check_answer(kind, answer, dict(pending))
    if kind in CONFIRMER_REQUIRED and not _is_text(actor_id):
        what = "schedule" if kind == "confirm_schedule_cells" else "ingredient"
        raise InvalidAnswer(f"{what} confirmation requires a confirmer ID")


def _check_answer(kind: str, answer: dict[str, Any], pending: dict[str, Any]) -> None:
    if kind == "choose_menu":
        # Two answer shapes, so it cannot use REQUIRED_ANSWER_KEYS.
        if not isinstance(answer, dict):
            raise InvalidAnswer("choose_menu answer must be an object")
        if SERVER_KEYS & answer.keys():
            raise InvalidAnswer("confirmed_by/confirmed_at are set by the server")
        _check_menu_choice(answer, pending)
        return
    if kind == "confirm_ingredients" and isinstance(answer, dict) and "use_photo" in answer:
        if (
            answer.keys() != {"use_photo"}
            or answer["use_photo"] is not True
            or pending.get("photo_option") is not True
        ):
            raise InvalidAnswer("use_photo must be true, offered, and submitted by itself")
        return
    key = REQUIRED_ANSWER_KEYS[kind]
    if not isinstance(answer, dict) or key not in answer:
        raise InvalidAnswer(f"{kind} answer requires {key}")
    if SERVER_KEYS & answer.keys():
        raise InvalidAnswer("confirmed_by/confirmed_at are set by the server")
    if kind in ("submit_fridge_image", "submit_schedule_image") and not _is_text(
        answer["image_id"]
    ):
        raise InvalidAnswer("image_id must be a non-empty string")
    if kind == "choose_alternative":
        # Only null declines; any other value must be one of the offered options.
        offered = {option["id"] for option in pending.get("options", [])}
        option_id = answer["option_id"]
        if option_id is not None and (not _is_text(option_id) or option_id not in offered):
            raise InvalidAnswer("option_id must be an offered option id or null")
    if kind == "choose_sides":
        menu_ids = answer[key]
        if answer.keys() != {key} or not isinstance(menu_ids, list) or len(menu_ids) > 3:
            raise InvalidAnswer("choose_sides accepts up to three offered menu ids")
        places = {option["menu_id"]: option["place"] for option in pending["options"]}
        if any(not _is_text(menu_id) or menu_id not in places for menu_id in menu_ids):
            raise InvalidAnswer("side menu must be offered")
        if len({places[menu_id] for menu_id in menu_ids}) != len(menu_ids):
            raise InvalidAnswer("choose only one side per place")
    if kind == "approve_plan" and not isinstance(answer["approved"], bool):
        raise InvalidAnswer("approved must be a boolean")
    if kind in ("choose_substitute", "approve_substitute"):
        if not isinstance(answer[key], bool) or answer.keys() != {key}:
            raise InvalidAnswer(f"{kind} requires only the boolean field {key}")
    if kind == "confirm_meal" and not isinstance(answer["ate"], bool):
        raise InvalidAnswer("ate must be a boolean")
    if kind == "confirm_taste" and not isinstance(answer["tasted_knowingly"], bool):
        raise InvalidAnswer("tasted_knowingly must be a boolean")
    # The plate photo is optional: null skips it.
    if kind == "submit_plate_image" and answer["image_id"] is not None:
        if not _is_text(answer["image_id"]):
            raise InvalidAnswer("image_id must be a non-empty string or null")
    if kind == "resolve_ingredients":
        _check_resolutions(answer["items"], pending)
    if kind == "confirm_ingredients":
        _check_ingredient_answers(answer["items"], pending)
    if kind == "confirm_schedule_cells":
        try:
            schedule_answer_rows(answer, pending, source_id=pending["source_id"])
        except ValueError as exc:
            raise InvalidAnswer(str(exc)) from exc


def _check_ingredient_answers(items: Any, pending: dict[str, Any]) -> None:
    """One answer per asked ingredient: ``present`` true/false, or ``without: true``.

    There is no "unknown" answer: "모르겠어요" is a guide in the app, not an answer
    (R3, PR #40), so an unsettled ingredient is never stored as absent.
    """
    if not isinstance(items, list) or not items:
        raise InvalidAnswer("items must be a non-empty list")
    expected = {item["ingredient_id"] for item in pending.get("items", [])}
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not _is_text(item.get("ingredient_id")):
            raise InvalidAnswer("each item requires an ingredient_id")
        has_present = "present" in item
        has_without = "without" in item
        if has_present == has_without:
            raise InvalidAnswer("each item needs exactly one of present or without")
        if has_present and not isinstance(item["present"], bool):
            raise InvalidAnswer("present must be true or false")
        if has_without and item["without"] is not True:
            raise InvalidAnswer("without must be true")
        seen.add(item["ingredient_id"])
    if seen != expected or len(seen) != len(items):
        raise InvalidAnswer("items must answer each asked ingredient exactly once")
