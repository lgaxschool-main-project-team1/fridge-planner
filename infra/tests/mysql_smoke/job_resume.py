"""Verify resume claims and idempotency against disposable MySQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

from app.db.connection import open_mysql
from app.graphs.runner import InvalidAnswer, JobForbidden
from app.jobs.creation import IdempotencyConflict
from app.jobs.resume import (
    ResumeDeadlinePassed,
    ResumeNotFound,
    ResumeVersionConflict,
    resume_job_once,
)


def main() -> None:
    household, parent, member, revoked, job_id, expired_id = (
        str(uuid4()) for _ in range(6)
    )
    meal_id, plate_id, taste_id = (str(uuid4()) for _ in range(3))
    now = datetime.now(UTC)
    deadline = (now + timedelta(minutes=5)).replace(tzinfo=None)
    key = uuid4()

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.executemany(
            "INSERT INTO app_user (id) VALUES (%s)",
            [(parent,), (member,), (revoked,)],
        )
        cursor.execute(
            "INSERT INTO household (id, display_name) VALUES (%s, 'CI job resume')",
            (household,),
        )
        cursor.executemany(
            """
            INSERT INTO household_membership (household_id, user_id, role, revoked_at)
            VALUES (%s, %s, %s, %s)
            """,
            [
                (household, parent, "parent", None),
                (household, member, "member", None),
                (household, revoked, "parent", now.replace(tzinfo=None)),
            ],
        )
        cursor.executemany(
            """
            INSERT INTO agent_job (
                id, household_id, created_by, graph, status, version,
                pending_type, pending_payload, deadline_at, created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, 'waiting', 3,
                %s, '{}', %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6)
            )
            """,
            [
                (job_id, household, parent, "dinner_plan", "approve_plan", deadline),
                (
                    expired_id,
                    household,
                    parent,
                    "dinner_plan",
                    "approve_plan",
                    now.replace(tzinfo=None),
                ),
                (meal_id, household, parent, "meal_record", "confirm_meal", deadline),
                (
                    plate_id,
                    household,
                    parent,
                    "meal_record",
                    "submit_plate_image",
                    deadline,
                ),
                (taste_id, household, parent, "meal_record", "confirm_taste", deadline),
            ],
        )

    request = {
        "household_id": household,
        "job_id": job_id,
        "actor_id": parent,
        "idempotency_key": key,
        "expected_version": 3,
        "confirmation_type": "approve_plan",
        "data": {"approved": True},
        "request_time": now,
    }

    def submit(**overrides):
        with open_mysql() as connection:
            return resume_job_once(connection, **{**request, **overrides})

    def expect_error(error_type, **overrides):
        try:
            submit(**overrides)
        except error_type:
            return
        raise AssertionError(f"Expected {error_type.__name__}")

    expect_error(ResumeNotFound, actor_id=revoked)
    expect_error(ResumeNotFound, household_id=str(uuid4()))
    expect_error(JobForbidden, actor_id=member)
    expect_error(ResumeDeadlinePassed, job_id=expired_id)
    expect_error(ResumeVersionConflict, expected_version=2)
    expect_error(InvalidAnswer, confirmation_type="confirm_meal", data={"ate": True})
    expect_error(InvalidAnswer, data={"approved": "true"})

    expect_error(
        JobForbidden,
        job_id=taste_id,
        actor_id=member,
        confirmation_type="confirm_taste",
        data={"tasted_knowingly": True},
    )
    for target_id, kind, answer in (
        (meal_id, "confirm_meal", {"ate": True}),
        (plate_id, "submit_plate_image", {"image_id": str(uuid4())}),
    ):
        member_response = {
            "job_id": target_id,
            "confirmation_type": kind,
            "data": answer,
        }
        expect_error(ResumeNotFound, actor_id=revoked, **member_response)
        snapshot, accepted = submit(actor_id=member, **member_response)
        assert accepted and snapshot["version"] == 4
        assert submit(actor_id=member, **member_response) == (snapshot, False)

    # The invalid submissions above must leave the waiting version and key usable.
    ready = Barrier(2)

    def race(_):
        ready.wait(timeout=15)
        return submit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(race, range(2)))

    assert sorted(accepted for _, accepted in results) == [False, True]
    snapshot = results[0][0]
    assert results[1][0] == snapshot
    assert snapshot["status"] == "running"
    assert snapshot["version"] == 4
    assert snapshot["pending_input"] is None

    assert submit() == (snapshot, False)
    expect_error(IdempotencyConflict, data={"approved": False})
    expect_error(ResumeVersionConflict, idempotency_key=uuid4())

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT status, version, accepted_input, accepted_by
            FROM agent_job WHERE id = %s
            """,
            (job_id,),
        )
        status, version, answer, actor = cursor.fetchone()
        assert (status, version) == ("resuming", 4)
        assert json.loads(answer) == {"approved": True}
        assert json.loads(actor) == {"id": parent, "role": "parent"}

        cursor.execute(
            "SELECT status, version, accepted_input FROM agent_job WHERE id = %s",
            (expired_id,),
        )
        assert cursor.fetchone() == ("waiting", 3, None)

    print("MySQL job resume: permissions, deadline, one claim, and replay verified.")


if __name__ == "__main__":
    main()
