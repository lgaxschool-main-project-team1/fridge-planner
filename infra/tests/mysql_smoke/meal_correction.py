"""Verify late corrections through the actual MySQL job ledger and graph B."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

from celery import Celery

from app.db.connection import open_mysql
from app.db.dinner_plans import read_dinner_plan
from app.db.meal_records import read_meal_records, save_meal_record
from app.jobs.creation import IdempotencyConflict
from app.jobs.execution import run_pending_job
from app.jobs.expire_meals import expire_waiting_meal
from app.jobs.meal_checks import MealCheckConflict, open_meal_check
from app.jobs.reader import read_mysql_job_summary
from app.jobs.resume import resume_job_once
from app.worker.config import JOB_TASK
from app.worker.tasks import register_job_task
from app.worker.tools_factory import tools_for_job


def main() -> None:
    household, parent, child, sibling, approval_job = (str(uuid4()) for _ in range(5))
    now = datetime.now(UTC)
    day = now.date() - timedelta(days=3)
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (parent,))
        cursor.execute("INSERT INTO household (id, display_name) VALUES (%s, 'CI')", (household,))
        cursor.execute(
            "INSERT INTO household_membership (household_id,user_id,role) VALUES (%s,%s,'parent')",
            (household, parent),
        )
        cursor.execute(
            """
            INSERT INTO household_consent_history
                (household_id, version, service_use, allergy_sensitive_data, product_improvement,
                 partner_display, changed_by, changed_at, policy_version)
            VALUES (%s, 1, 1, 0, 0, 0, %s, UTC_TIMESTAMP(6), 'ci')
            """,
            (household, parent),
        )
        cursor.execute(
            "INSERT INTO household_profile (household_id, version, profile) VALUES (%s, 1, %s)",
            (
                household,
                json.dumps(
                    {
                        "members": [
                            {"kind": "child", "member_id": child},
                            {"kind": "child", "member_id": sibling},
                        ]
                    }
                ),
            ),
        )
        cursor.execute(
            """
            INSERT INTO agent_job
                (id, household_id, created_by, graph, status, version, request_payload,
                 accepted_input, accepted_by, accepted_at, created_at, updated_at)
            VALUES (%s, %s, %s, 'dinner_plan', 'resuming', 2, %s, '{}', %s,
                    UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """,
            (
                approval_job,
                household,
                parent,
                json.dumps({"meal_date": str(day)}),
                json.dumps({"id": parent, "role": "parent"}),
            ),
        )
    result = {
        "status": "approved",
        "menu": {"name": "CI"},
        "challenge_vegetable": "브로콜리",
        "food_groups": [],
    }
    assert (
        run_pending_job(
            approval_job, open_connection=open_mysql, invoke_graph=lambda *_: {"result": result}
        )
        == "saved"
    )
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        saved = read_mysql_job_summary(connection, approval_job, household)["result"]
        plan_id = saved["plan_id"]
        jobs = {j["child_id"]: j["job_id"] for j in saved["meal_record_jobs"]}
        cursor.execute(
            "SELECT id, household_id, version, pending_type, request_payload "
            "FROM agent_job WHERE id=%s",
            (jobs[child],),
        )
        assert expire_waiting_meal(connection, cursor.fetchone())
        [original] = read_meal_records(connection, household, child, day, day)
        assert original["revision"] == 1 and original["status"] == "unconfirmed"

    def open_check(key, *, child_id=child):
        with open_mysql() as connection:
            return open_meal_check(
                connection,
                household_id=household,
                actor_id=parent,
                plan_id=plan_id,
                child_id=child_id,
                idempotency_key=key,
                now=now,
            )

    start = Barrier(2)
    keys = [uuid4(), uuid4()]

    def race(key):
        start.wait(timeout=15)
        try:
            return open_check(key), key
        except MealCheckConflict:
            return None, key

    with ThreadPoolExecutor(max_workers=2) as pool:
        [(job_id, key)] = [item for item in pool.map(race, keys) if item[0] is not None]
    assert open_check(key) == job_id
    try:
        open_check(key, child_id=sibling)
    except IdempotencyConflict:
        pass
    else:
        raise AssertionError("Changing the child must conflict with the original request")
    with open_mysql() as connection:
        assert read_meal_records(connection, household, child, day, day) == [original]
        latest = read_dinner_plan(connection, household, plan_id)["meal_record_jobs"]
        assert {j["child_id"]: j["job_id"] for j in latest} == {**jobs, child: job_id}
        pending = read_mysql_job_summary(connection, job_id, household)
        assert pending["pending_input"]["type"] == "confirm_meal"
        assert pending["pending_input"]["plan_id"] == plan_id
        _, accepted = resume_job_once(
            connection,
            household_id=household,
            job_id=job_id,
            actor_id=parent,
            idempotency_key=uuid4(),
            expected_version=pending["version"],
            confirmation_type="confirm_meal",
            data={"ate": False},
            request_time=now,
        )
        assert accepted
    with Celery("meal-correction-smoke") as worker:
        register_job_task(worker, tools_for_job=tools_for_job)
        assert worker.tasks[JOB_TASK](job_id) == "saved"
        assert worker.tasks[JOB_TASK](job_id) == "skipped"
    with open_mysql() as connection:
        [corrected] = read_meal_records(connection, household, child, day, day)
        assert corrected["revision"] == 2 and corrected["status"] == "not_eaten"
        assert corrected["plan_id"] == plan_id
        assert read_meal_records(connection, household, sibling, day, day) == []
        assert read_mysql_job_summary(connection, jobs[child], household)["status"] == "expired"
    assert open_check(key) == job_id

    def expire(job):
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute("UPDATE agent_job SET deadline_at=UTC_TIMESTAMP(6) WHERE id=%s", (job,))
            cursor.execute(
                "SELECT id, household_id, version, pending_type, request_payload "
                "FROM agent_job WHERE id=%s",
                (job,),
            )
            row = cursor.fetchone()
            assert expire_waiting_meal(connection, row)
            assert not expire_waiting_meal(connection, row)
            [current] = read_meal_records(connection, household, child, day, day)
            return current, read_mysql_job_summary(connection, job, household)

    def reply(worker, job, kind, data):
        with open_mysql() as connection:
            pending = read_mysql_job_summary(connection, job, household)
            assert pending["pending_input"]["type"] == kind
            _, accepted = resume_job_once(
                connection,
                household_id=household,
                job_id=job,
                actor_id=parent,
                idempotency_key=uuid4(),
                expected_version=pending["version"],
                confirmation_type=kind,
                data=data,
                request_time=now,
            )
            assert accepted
        assert worker.tasks[JOB_TASK](job) == "saved"

    assert expire(open_check(uuid4()))[0] == corrected
    with Celery("meal-correction-deadline-smoke") as worker:
        register_job_task(worker, tools_for_job=tools_for_job)
        for version, wait_for_taste in ((3, False), (4, True)):
            job = open_check(uuid4())
            reply(worker, job, "confirm_meal", {"ate": True})
            if wait_for_taste:
                reply(worker, job, "submit_plate_image", {"image_id": None})
            current, expired = expire(job)
            assert current["status"] == "confirmed" and current["revision"] == version
            assert current["tasted_knowingly"] is None
            assert not expired["result"].get("record_preserved", False)

        for answer, revision in ((True, 5), (False, 7)):
            with_taste = open_check(uuid4())
            reply(worker, with_taste, "confirm_meal", {"ate": True})
            reply(worker, with_taste, "submit_plate_image", {"image_id": None})
            reply(worker, with_taste, "confirm_taste", {"tasted_knowingly": answer})
            with open_mysql() as connection:
                [answered] = read_meal_records(connection, household, child, day, day)
            assert answered["revision"] == revision and answered["tasted_knowingly"] is answer

            unanswered = open_check(uuid4())
            reply(worker, unanswered, "confirm_meal", {"ate": True})
            reply(worker, unanswered, "submit_plate_image", {"image_id": None})
            current, expired = expire(unanswered)
            assert current["revision"] == revision + 1 and current["tasted_knowingly"] is answer
            assert expired["result"]["tasted_knowingly"] is answer

        job = open_check(uuid4())
        reply(worker, job, "confirm_meal", {"ate": True})
        other = save_meal_record({**current, "plan_id": str(uuid4())}, str(uuid4()))
        preserved, expired = expire(job)
        assert preserved == other and expired["result"]["record_preserved"] is True
    print("MySQL meal correction deadlines: B1, B2, B5, prior taste and another plan verified.")
    print("MySQL meal correction: one B1, stable replay and one child-only revision verified.")


if __name__ == "__main__":
    main()
