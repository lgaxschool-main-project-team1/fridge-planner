"""Validate and persist one resume request before dispatching it to the worker."""

import json
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any
from uuid import UUID

from pymysql.connections import Connection

from app.db.households.consents import require_service_consent
from app.db.idempotency import claim_request_key, save_request_result
from app.db.label_declarations import (
    family_declarations,
    read_profile_version,
    record_declarations,
)
from app.graphs.runner import InvalidAnswer, validate_answer
from app.jobs.accept_response import accept_job_response
from app.jobs.creation import IdempotencyConflict
from app.jobs.reader import is_job_id


class ResumeNotFound(Exception):
    """The job is missing or the caller is outside its household."""


class ResumeDeadlinePassed(Exception):
    """The accepted response window has closed."""


class ResumeVersionConflict(Exception):
    """The job has moved away from this confirmation."""


def resume_job_once(
    connection: Connection,
    *,
    household_id: str,
    job_id: str,
    actor_id: str,
    idempotency_key: UUID,
    expected_version: int,
    confirmation_type: str,
    data: dict[str, Any],
    request_time: datetime,
) -> tuple[dict[str, Any], bool]:
    """Return the original response snapshot and whether this call accepted it."""
    if not is_job_id(job_id):
        raise ResumeNotFound
    if request_time.utcoffset() is None:
        raise ValueError("request_time must include a timezone")
    now = request_time.astimezone(timezone.utc).replace(tzinfo=None)

    request_path = f"/v1/households/{{hid}}/jobs/{job_id}/responses"
    key_scope = (actor_id, household_id, request_path, str(idempotency_key))
    try:
        payload = json.dumps(
            {
                "expected_version": expected_version,
                "type": confirmation_type,
                "data": data,
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise InvalidAnswer("Response data must be valid JSON") from error
    request_hash = sha256(payload.encode("utf-8")).digest()

    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT role FROM household_membership
                WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL
                FOR SHARE
                """,
                (household_id, actor_id),
            )
            membership = cursor.fetchone()
            if membership is None:
                raise ResumeNotFound

            cursor.execute(
                """
                SELECT graph, status, version, pending_type, pending_payload, deadline_at
                FROM agent_job
                WHERE id = %s AND household_id = %s
                FOR UPDATE
                """,
                (job_id, household_id),
            )
            job = cursor.fetchone()
            if job is None:
                raise ResumeNotFound

            (role,) = membership

            stored_hash, stored_result = claim_request_key(cursor, key_scope, request_hash)
            if stored_hash != request_hash:
                raise IdempotencyConflict("Request key was used for different input")
            if stored_result is not None:
                snapshot = json.loads(stored_result)
                connection.commit()
                return snapshot, False

            graph, status, version, pending_type, raw_pending, deadline = job
            if status == "expired":
                raise ResumeDeadlinePassed
            if status != "waiting":
                raise ResumeVersionConflict
            if deadline is not None and deadline <= now:
                raise ResumeDeadlinePassed
            if version != expected_version:
                raise ResumeVersionConflict
            if pending_type != confirmation_type:
                raise InvalidAnswer("Response type does not match the waiting job")

            pending_payload = json.loads(raw_pending) if raw_pending is not None else {}
            if not isinstance(pending_payload, dict):
                raise RuntimeError("Stored pending payload must be a JSON object")
            validate_answer(
                {**pending_payload, "kind": pending_type},
                data,
                actor_role=role,
                actor_id=actor_id,
            )
            if graph == "dinner_plan":
                require_service_consent(cursor, household_id, lock=True)
            declarations: list[tuple[str, int]] = []
            if graph == "dinner_plan" and pending_type == "resolve_ingredients":
                # #400: a parent "표시 확인했어요" on a family product is saved with
                # the answer, so the worker sees it as a proof when it resumes.
                try:
                    declarations = family_declarations(data["items"], job_id=job_id)
                except ValueError as error:
                    raise InvalidAnswer(str(error)) from error
            if declarations:
                current_version = read_profile_version(cursor, household_id)
                if any(version != current_version for _, version in declarations):
                    raise InvalidAnswer(
                        "Household profile changed after label confirmation was requested"
                    )
            if not accept_job_response(
                connection,
                job_id=job_id,
                household_id=household_id,
                pending_type=pending_type,
                expected_version=expected_version,
                response_data=data,
                actor_id=actor_id,
                actor_role=role,
                request_time=request_time,
            ):
                # This transaction holds the job row lock from the read above.
                raise ResumeVersionConflict
            if declarations:
                record_declarations(
                    cursor,
                    household_id=household_id,
                    job_id=job_id,
                    actor_id=actor_id,
                    declarations=declarations,
                    now=now,
                )

            snapshot = {
                "job_id": job_id,
                "graph": graph,
                "status": "running",
                "version": version + 1,
                "pending_input": None,
                "result_status": None,
                "result": None,
            }
            save_request_result(cursor, key_scope, snapshot)

        connection.commit()
        return snapshot, True
    except Exception:
        connection.rollback()
        raise
