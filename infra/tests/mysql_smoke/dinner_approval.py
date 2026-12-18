"""Test A approval fan-out and real persisted graph B responses on MySQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from celery import Celery
from fastapi import Response
from PIL import Image
from pymysql.err import ProgrammingError

from app.api.auth import AuthenticatedUser
from app.api.meal_records import (
    PlateCalendarQuery,
    WeeklyBalanceQuery,
    get_plate_calendar,
    get_weekly_balance,
)
from app.db.connection import open_mysql
from app.db import shopping
from app.db.dinner_plans import list_dinner_plans, read_dinner_plan
from app.db.households.images import read_stored_plate_key
from app.db.meal_records import enqueue_meal_photo_cleanup, save_meal_record
from app.jobs.accept_response import accept_job_response
from app.jobs.cleanup_meal_photos import cleanup_meal_photos
from app.jobs.dispatch import dispatch_pending_jobs, dispatch_stale_jobs
from app.jobs.execution import run_pending_job
from app.jobs.expire_meals import _checkpoint_values, expire_due_meals, expire_waiting_meal
from app.jobs.reader import read_mysql_job_summary
from app.tools.menu_context import build_menu_context
from app.worker.config import JOB_TASK
from app.worker.tasks import register_job_task
from app.worker.tools_factory import tools_for_job

household_id, user_id, source_id, first, second = (str(uuid4()) for _ in range(5))
meal_date = date.today().isoformat()
now = datetime.now(timezone.utc)
approval = {
    "status": "approved",
    "menu": {"menu_id": "C001", "name": "시연 메뉴"},
    "challenge_vegetable": "브로콜리",
    "food_groups": ["채소"],
    "ingredients": [
        {"ingredient_id": "onion", "name": "양파", "unit": "g", "need_min": 80, "need_max": 100, "to_buy": True},
    ],
    "to_buy": ["onion"],
}

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))
    cursor.execute(
        "INSERT INTO household (id, display_name) VALUES (%s, 'Approval smoke')",
        (household_id,),
    )
    cursor.execute(
        """
        INSERT INTO household_consent_history
            (household_id, version, service_use, allergy_sensitive_data, product_improvement,
             partner_display, changed_by, changed_at, policy_version)
        VALUES (%s, 1, 1, 0, 0, 0, %s, UTC_TIMESTAMP(6), 'ci')
        """,
        (household_id, user_id),
    )
    cursor.execute(
        "INSERT INTO household_profile (household_id, version, profile) VALUES (%s, 1, %s)",
        (
            household_id,
            json.dumps(
                {
                    "members": [
                        {"kind": "child", "member_id": first},
                        {"kind": "child", "member_id": second},
                    ]
                }
            ),
        ),
    )


def seed_approval(job_id, household_id):
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            INSERT INTO agent_job
              (id, household_id, created_by, graph, status, version, request_payload,
               accepted_input, accepted_by, accepted_at, created_at, updated_at)
            VALUES (%s, %s, %s, 'dinner_plan', 'resuming', 2, %s, %s, %s,
                    UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """,
            (
                job_id,
                household_id,
                user_id,
                json.dumps({"meal_date": meal_date}),
                json.dumps({"approved": True}),
                json.dumps({"id": user_id, "role": "parent"}),
            ),
        )


seed_approval(source_id, household_id)


def invoke_approved_graph(job, response):
    assert response["approved"] is True
    return {"result": approval}


def approve():
    return run_pending_job(
        source_id, open_connection=open_mysql, invoke_graph=invoke_approved_graph
    )


assert approve() == "saved"
assert approve() == "skipped"
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    plan = read_mysql_job_summary(connection, source_id, household_id)["result"]
    jobs = {row["child_id"]: row["job_id"] for row in plan["meal_record_jobs"]}
    assert set(jobs) == {first, second}
    assert plan["version"] == 1
    cursor.execute("SELECT COUNT(*) FROM dinner_plan WHERE source_job_id=%s", (source_id,))
    assert cursor.fetchone() == (1,)
    cursor.execute(
        "SELECT COUNT(*) FROM dinner_plan_child_job WHERE plan_id=%s", (plan["plan_id"],)
    )
    assert cursor.fetchone() == (2,)

day = date.fromisoformat(meal_date)
member = AuthenticatedUser(user_id, frozenset({household_id}))


def calendar_for(child_id):
    response = Response()
    result = get_plate_calendar(
        UUID(household_id),
        response,
        member,
        PlateCalendarQuery(child_id=UUID(child_id), month=meal_date[:7]),
    )
    assert response.headers["Cache-Control"] == "no-store"
    return result.days[day.day - 1]


assert calendar_for(first).status == "pending"
assert calendar_for(second).status == "pending"
assert (
    get_plate_calendar(
        UUID(household_id),
        Response(),
        member,
        PlateCalendarQuery(child_id=uuid4(), month=meal_date[:7]),
    ).status_code
    == 404
)

app = Celery("meal-record-smoke")
register_job_task(app, tools_for_job=tools_for_job)


def answer(child, kind, data, *, redispatch=False) -> dict:
    job_id = jobs[child]
    with open_mysql() as connection:
        state = read_mysql_job_summary(connection, job_id, household_id)
        assert state["pending_input"]["type"] == kind
        if redispatch:
            with closing(connection.cursor()) as cursor:
                cursor.execute(
                    "UPDATE agent_job SET next_dispatch_at = UTC_TIMESTAMP(6) + INTERVAL 5 MINUTE "
                    "WHERE id = %s",
                    (job_id,),
                )
        assert accept_job_response(
            connection,
            job_id=job_id,
            household_id=household_id,
            pending_type=kind,
            expected_version=state["version"],
            response_data=data,
            actor_id=user_id,
            actor_role="parent",
            request_time=now,
        )
        if redispatch:
            with closing(connection.cursor()) as cursor:
                cursor.execute("SELECT next_dispatch_at FROM agent_job WHERE id = %s", (job_id,))
                assert cursor.fetchone() == (None,)
    if not redispatch:
        assert app.tasks[JOB_TASK](job_id) == "saved"
        with open_mysql() as connection:
            return read_mysql_job_summary(connection, job_id, household_id)

    notifications = []
    with open_mysql() as connection:
        for _ in range(2):
            dispatch_pending_jobs(connection, publish=notifications.append)
        auto_notifications = []
        dispatch_stale_jobs(connection, publish=auto_notifications.append)
        assert job_id not in auto_notifications

        with closing(connection.cursor()) as cursor:
            cursor.execute(
                "UPDATE agent_job SET updated_at = UTC_TIMESTAMP(6) - INTERVAL 3 MINUTE "
                "WHERE id IN (%s, %s)",
                (job_id, jobs[second]),
            )

        attempted = []

        def fail_publish(candidate):
            if candidate == job_id:
                attempted.append(candidate)
                raise OSError("test publish failure")

        try:
            dispatch_stale_jobs(connection, publish=fail_publish)
        except OSError:
            pass
        else:
            raise AssertionError("expected publish failure")
        assert attempted == [job_id]
        dispatch_stale_jobs(connection, publish=auto_notifications.append)
        assert job_id not in auto_notifications
        assert jobs[second] not in auto_notifications

        with closing(connection.cursor()) as cursor:
            cursor.execute(
                "UPDATE agent_job SET next_dispatch_at = UTC_TIMESTAMP(6) WHERE id = %s",
                (job_id,),
            )

        def notify(_):
            with open_mysql() as candidate_connection:
                dispatch_stale_jobs(candidate_connection, publish=auto_notifications.append)

        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(notify, range(2)))
        assert auto_notifications.count(job_id) == 1
        assert jobs[second] not in auto_notifications
        pending = read_mysql_job_summary(connection, job_id, household_id)
        assert pending["status"] == "running"
        assert pending["version"] == state["version"] + 1
    assert notifications.count(job_id) == 2
    print("MySQL automatic dispatch: age, cooldown, broker failure and waiting exclusion verified.")
    assert jobs[second] not in notifications

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(app.tasks[JOB_TASK], [job_id, job_id]))
    assert sorted(outcomes) == ["saved", "skipped"], outcomes
    with open_mysql() as connection:
        resumed = read_mysql_job_summary(connection, job_id, household_id)
    assert resumed["version"] == state["version"] + 3
    assert resumed["pending_input"]["type"] == "submit_plate_image"
    print("MySQL dinner redispatch: duplicate notifications were claimed once.")
    return resumed


# Recovery can advance the ledger version before the first B1 response.
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("UPDATE agent_job SET version=version+2 WHERE id=%s", (jobs[first],))

after_meal = answer(first, "confirm_meal", {"ate": True}, redispatch=True)
after_photo = answer(first, "submit_plate_image", {"image_id": None})
after_taste = answer(first, "confirm_taste", {"tasted_knowingly": True})
with open_mysql() as connection:
    assert (
        read_mysql_job_summary(connection, jobs[second], household_id)["pending_input"]["type"]
        == "confirm_meal"
    )

after_not_eaten = answer(second, "confirm_meal", {"ate": False})
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        "SELECT child_id, record FROM meal_record WHERE household_id=%s", (household_id,)
    )
    records = {child: json.loads(record) for child, record in cursor.fetchall()}
assert records[first]["status"] == "confirmed"
assert records[first]["tasted_knowingly"] is True
assert records[second]["status"] == "not_eaten"
assert records[second]["tasted_knowingly"] is None
assert calendar_for(first).status == "tasted"
assert calendar_for(second).meal_status == "not_eaten"
assert {row["plan_id"] for row in records.values()} == {plan["plan_id"]}
# Recommendations use the first registered child and only prior confirmed meals.
today_context = build_menu_context(household_id, meal_date, conditions={})
assert today_context["recent_menu_ids"] == []
assert today_context["yesterday_menu_ids"] == []
tomorrow = (date.fromisoformat(meal_date) + timedelta(days=1)).isoformat()
tomorrow_context = build_menu_context(household_id, tomorrow, conditions={})
assert tomorrow_context["recent_menu_ids"] == ["C001"]
assert tomorrow_context["yesterday_menu_ids"] == ["C001"]
day_after = (date.fromisoformat(meal_date) + timedelta(days=2)).isoformat()
older_context = build_menu_context(household_id, day_after, conditions={})
assert older_context["recent_menu_ids"] == ["C001"]
assert older_context["yesterday_menu_ids"] == []
assert tomorrow_context["food_group_counts"] == {"채소": 1}
second_context = build_menu_context(household_id, tomorrow, child_id=second, conditions={})
assert second_context["recent_menu_ids"] == ["C001"]
assert second_context["food_group_counts"] == {}

# Exercise both-confirmed and only-second-confirmed without altering later fixture expectations.
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    update_status = """
        UPDATE meal_record SET record=JSON_SET(record, '$.status', %s)
        WHERE household_id=%s AND child_id=%s AND meal_date=%s
    """
    try:
        cursor.execute(update_status, ("confirmed", household_id, second, meal_date))
        assert build_menu_context(household_id, tomorrow, conditions={})["recent_menu_ids"] == [
            "C001"
        ]
        cursor.execute(update_status, ("not_eaten", household_id, first, meal_date))
        only_second = build_menu_context(household_id, tomorrow, conditions={})
        assert only_second["recent_menu_ids"] == ["C001"]
        assert only_second["yesterday_menu_ids"] == ["C001"]
        assert only_second["food_group_counts"] == {}
    finally:
        cursor.execute(update_status, ("confirmed", household_id, first, meal_date))
        cursor.execute(update_status, ("not_eaten", household_id, second, meal_date))
print("MySQL menu context: household history deduplicates plans and counts only first child groups.")
correcting_job = str(uuid4())
corrected = save_meal_record({**records[first], "tasted_knowingly": False}, correcting_job)
assert corrected["revision"] == 2
original_replayed = save_meal_record(records[first], jobs[first]) == records[first]
correction_replayed = save_meal_record(corrected, correcting_job) == corrected
assert original_replayed and correction_replayed
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        "SELECT revision FROM meal_record WHERE household_id=%s AND child_id=%s",
        (household_id, first),
    )
    revision_unchanged = cursor.fetchone() == (2,)
    assert revision_unchanged

empty_household = str(uuid4())
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        "INSERT INTO household (id, display_name) VALUES (%s, 'Approval without children')",
        (empty_household,),
    )
    cursor.execute(
        """
        INSERT INTO household_consent_history
            (household_id, version, service_use, allergy_sensitive_data, product_improvement,
             partner_display, changed_by, changed_at, policy_version)
        VALUES (%s, 1, 1, 0, 0, 0, %s, UTC_TIMESTAMP(6), 'ci')
        """,
        (empty_household, user_id),
    )

substitute_id, invalid_id = str(uuid4()), str(uuid4())
for job_id, target, result in (
    (
        substitute_id,
        empty_household,
        {**approval, "status": "substitute", "accepted": True, "challenge_vegetable": None},
    ),
    (invalid_id, household_id, {"status": "approved"}),
):
    seed_approval(job_id, target)
    assert (
        run_pending_job(
            job_id,
            open_connection=open_mysql,
            invoke_graph=lambda *_: {"result": result},
        )
        == "saved"
    )

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    result = read_mysql_job_summary(connection, substitute_id, empty_household)["result"]
    assert result["status"] == "substitute" and result["meal_record_jobs"] == []
    cursor.execute("SELECT status, error_code FROM agent_job WHERE id=%s", (invalid_id,))
    assert cursor.fetchone() == ("failed", "INVALID_DINNER_APPROVAL")
    cursor.execute("SELECT COUNT(*) FROM dinner_plan WHERE source_job_id=%s", (invalid_id,))
    assert cursor.fetchone() == (0,)
print("MySQL dinner approval: one plan, two independent B1 jobs and dinner records verified.")

second_plan_job = str(uuid4())
seed_approval(second_plan_job, household_id)
assert (
    run_pending_job(
        second_plan_job,
        open_connection=open_mysql,
        invoke_graph=lambda *_: {
            "result": {
                **approval,
                "status": "substitute",
                "accepted": True,
                "product": {"product_id": "PROBE", "name": "시연 상품", "source": "mock"},
            },
        },
    )
    == "saved"
)

with open_mysql() as connection:
    (first_page,) = list_dinner_plans(
        connection, household_id, start_date=day, end_date=day, before=None, limit=1
    )
    (second_page,) = list_dinner_plans(
        connection,
        household_id,
        start_date=day,
        end_date=day,
        before=(first_page["meal_date"], first_page["plan_id"]),
        limit=2,
    )
    assert first_page["plan_id"] > second_page["plan_id"]
    ordered = (first_page, second_page)
    assert {row["status"] for row in ordered} == {"approved", "substitute"}
    assert all(
        len(read_dinner_plan(connection, household_id, row["plan_id"])["meal_record_jobs"]) == 2
        for row in ordered
    )
    assert read_dinner_plan(connection, empty_household, first_page["plan_id"]) is None
    assert (
        list_dinner_plans(
            connection,
            household_id,
            start_date=None,
            end_date=None,
            before=(second_page["meal_date"], second_page["plan_id"]),
            limit=2,
        )
        == []
    )
print("MySQL dinner history: same-date cursor, household scope and both approval types verified.")

# Use a new pair of children so B1 and B2 can create initial records.
unanswered, eaten = str(uuid4()), str(uuid4())
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        "UPDATE household_profile SET profile=%s WHERE household_id=%s",
        (
            json.dumps(
                {"members": [{"kind": "child", "member_id": cid} for cid in (unanswered, eaten)]}
            ),
            household_id,
        ),
    )


def approve_for_expiry():
    job_id = str(uuid4())
    seed_approval(job_id, household_id)
    assert (
        run_pending_job(job_id, open_connection=open_mysql, invoke_graph=invoke_approved_graph)
        == "saved"
    )
    with open_mysql() as connection:
        return {
            row["child_id"]: row["job_id"]
            for row in read_mysql_job_summary(connection, job_id, household_id)["result"][
                "meal_record_jobs"
            ]
        }


jobs = approve_for_expiry()
answer(eaten, "confirm_meal", {"ate": True})
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        "UPDATE agent_job SET deadline_at=UTC_TIMESTAMP(6)+INTERVAL 1 HOUR WHERE id IN (%s,%s)",
        (jobs[unanswered], jobs[eaten]),
    )
    assert expire_due_meals(connection) == (0, 0)
    cursor.execute(
        "UPDATE agent_job SET deadline_at=UTC_TIMESTAMP(6) WHERE id IN (%s,%s)",
        (jobs[unanswered], jobs[eaten]),
    )
    assert expire_due_meals(connection) == (2, 0)
    assert expire_due_meals(connection) == (0, 0)
    assert read_mysql_job_summary(connection, jobs[unanswered], household_id)["status"] == "expired"
    completed = read_mysql_job_summary(connection, jobs[eaten], household_id)
    assert completed["result_status"] == "approved"
    assert completed["result"]["deadline_passed"] is True
    assert completed["result"]["tasted_knowingly"] is None
    cursor.execute(
        "SELECT child_id, record FROM meal_record WHERE household_id=%s AND child_id IN (%s,%s)",
        (household_id, unanswered, eaten),
    )
    expired_records = {child: json.loads(record) for child, record in cursor.fetchall()}
    assert expired_records[unanswered]["status"] == "unconfirmed"
    assert expired_records[eaten]["status"] == "confirmed"

jobs = approve_for_expiry()
answer(eaten, "confirm_meal", {"ate": True})
answer(eaten, "submit_plate_image", {"image_id": None})
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        """
        SELECT id, household_id, version, pending_type, request_payload
        FROM agent_job WHERE id=%s
        """,
        (jobs[eaten],),
    )
    stale = cursor.fetchone()
    assert expire_waiting_meal(connection, stale) is False  # still before the deadline
    cursor.execute(
        "UPDATE agent_job SET version=version+1, deadline_at=UTC_TIMESTAMP(6) WHERE id=%s",
        (jobs[eaten],),
    )
    assert expire_waiting_meal(connection, stale) is False
    assert expire_due_meals(connection) == (1, 0)
    final = read_mysql_job_summary(connection, jobs[eaten], household_id)["result"]
    assert final["deadline_passed"] is True and final["record_preserved"] is True
    cursor.execute(
        "SELECT record FROM meal_record WHERE household_id=%s AND child_id=%s",
        (household_id, eaten),
    )
    assert json.loads(cursor.fetchone()[0]) == expired_records[eaten]
    cursor.execute(
        """
        UPDATE agent_job SET pending_type='submit_plate_image', deadline_at=UTC_TIMESTAMP(6)
        WHERE id=%s
        """,
        (jobs[unanswered],),
    )
    before_failure = read_mysql_job_summary(connection, jobs[unanswered], household_id)
    assert expire_due_meals(connection) == (0, 1)  # B2 checkpoint missing
    assert read_mysql_job_summary(connection, jobs[unanswered], household_id) == before_failure
blocked = jobs[unanswered]
jobs = approve_for_expiry()
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        """
        UPDATE agent_job SET pending_type='confirm_taste',
            deadline_at=UTC_TIMESTAMP(6)-INTERVAL 2 DAY
        WHERE id=%s
        """,
        (jobs[eaten],),
    )
    cursor.execute(
        "UPDATE agent_job SET deadline_at=UTC_TIMESTAMP(6)-INTERVAL 2 DAY WHERE id=%s",
        (blocked,),
    )
    cursor.execute(
        "UPDATE agent_job SET deadline_at=UTC_TIMESTAMP(6) WHERE id=%s", (jobs[unanswered],)
    )
    assert expire_due_meals(connection, limit=2) == (1, 2)
    assert read_mysql_job_summary(connection, jobs[unanswered], household_id)["status"] == "expired"
    for job_id in (blocked, jobs[eaten]):
        assert read_mysql_job_summary(connection, job_id, household_id)["status"] == "needs_input"

jobs = approve_for_expiry()
answer(unanswered, "confirm_meal", {"ate": True})
answer(unanswered, "submit_plate_image", {"image_id": None})
photo_job, photo_id, other_photo = jobs[unanswered], str(uuid4()), str(uuid4())
original_key = f"images/smoke/{photo_id}"
other_key = f"images/smoke/{other_photo}"
crop = {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6}
# Exercise an accepted photo and a previous reject whose reservation failed.
checkpoint = {
    **_checkpoint_values(photo_job),
    "image_id": photo_id,
    "calendar_crop": crop,
    "deferred_plate_cleanup": [other_photo],
}
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.executemany(
        """
        INSERT INTO household_image
            (id, household_id, uploaded_by, image_type, status, original_object_key,
             created_at, updated_at)
        VALUES (%s, %s, %s, 'plate_after', 'stored', %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
        """,
        [
            (photo_id, household_id, user_id, original_key),
            (other_photo, household_id, user_id, other_key),
        ],
    )
    # A pending delete-only reservation for a still-stored photo can gain the accepted crop.
    assert enqueue_meal_photo_cleanup(
        cursor, job_id=photo_job, household_id=household_id, image_id=photo_id, crop=None
    )
    assert enqueue_meal_photo_cleanup(
        cursor, job_id=photo_job, household_id=household_id, image_id=other_photo, crop=None
    )
    cursor.execute("UPDATE agent_job SET deadline_at=UTC_TIMESTAMP(6) WHERE id=%s", (photo_job,))
    cursor.execute(
        """
        SELECT id, household_id, version, pending_type, request_payload
        FROM agent_job WHERE id=%s
        """,
        (photo_job,),
    )
    candidate = cursor.fetchone()
    assert candidate[3] == "confirm_taste"
    with patch("app.jobs.expire_meals._checkpoint_values", return_value=checkpoint):
        assert expire_waiting_meal(connection, candidate) is True
        assert expire_waiting_meal(connection, candidate) is False

    final = read_mysql_job_summary(connection, photo_job, household_id)
    assert final["status"] == "completed" and final["result"]["deadline_passed"] is True
    assert final["result"]["meal_status"] == "confirmed"
    assert final["result"]["tasted_knowingly"] is None
    assert photo_id not in json.dumps(final) and other_photo not in json.dumps(final)
    cursor.execute(
        "SELECT household_id, image_id, calendar_crop FROM meal_photo_cleanup WHERE job_id=%s",
        (photo_job,),
    )
    requests = {
        (household, image): json.loads(raw_crop) if raw_crop is not None else None
        for household, image, raw_crop in cursor.fetchall()
    }
    assert requests == {(household_id, photo_id): crop, (household_id, other_photo): None}
    cursor.execute("SELECT status FROM household_image WHERE id=%s", (other_photo,))
    assert cursor.fetchone() == ("deleting",)
    assert read_stored_plate_key(
        connection, household_id=UUID(household_id), image_id=UUID(other_photo)
    ) is None
    assert not enqueue_meal_photo_cleanup(
        cursor, job_id=photo_job, household_id=household_id, image_id=other_photo, crop=crop
    )
    cursor.execute(
        "SELECT calendar_crop FROM meal_photo_cleanup WHERE job_id=%s AND image_id=%s",
        (photo_job, other_photo),
    )
    assert cursor.fetchone() == (None,)
    cursor.execute("SELECT status FROM household_image WHERE id=%s", (photo_id,))
    assert cursor.fetchone() == ("stored",)
assert calendar_for(unanswered).image_id is None
print("MySQL meal expiry: B5 queues the accepted and deferred rejected photos once each.")

s3 = Mock()
jpeg = BytesIO()
Image.new("RGB", (48, 48), "green").save(jpeg, format="JPEG")
s3.get_object.return_value = {"Body": BytesIO(jpeg.getvalue())}
deletes = []


def delete_object(**kwargs):
    key = kwargs["Key"]
    deletes.append(key)
    if key == original_key and deletes.count(key) == 1:
        raise OSError("temporary S3 failure")


s3.delete_object.side_effect = delete_object
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        "UPDATE meal_photo_cleanup SET created_at=created_at-INTERVAL 1 SECOND "
        "WHERE job_id=%s AND image_id=%s",
        (photo_job, photo_id),
    )
    assert cleanup_meal_photos(connection, s3=s3, bucket="smoke", limit=1) == (0, 1)
    cursor.execute("SELECT COUNT(*) FROM meal_photo_cleanup")
    assert cursor.fetchone() == (2,)
    assert cleanup_meal_photos(connection, s3=s3, bucket="smoke", limit=1) == (1, 0)
    cursor.execute("SELECT job_id, image_id FROM meal_photo_cleanup")
    assert cursor.fetchall() == ((photo_job, photo_id),)
    cursor.execute("SELECT status FROM household_image WHERE id=%s", (photo_id,))
    assert cursor.fetchone() == ("finalizing",)
    cursor.execute("SELECT status FROM household_image WHERE id=%s", (other_photo,))
    assert cursor.fetchone() == ("deleted",)

    assert cleanup_meal_photos(connection, s3=s3, bucket="smoke", limit=1) == (0, 0)
    cursor.execute(
        "UPDATE meal_photo_cleanup SET next_attempt_at=UTC_TIMESTAMP(6) WHERE job_id=%s",
        (photo_job,),
    )
    assert cleanup_meal_photos(connection, s3=s3, bucket="smoke", limit=1) == (1, 0)
    assert cleanup_meal_photos(connection, s3=s3, bucket="smoke", limit=1) == (0, 0)
    cursor.execute(
        "SELECT status, finalized_object_key FROM household_image WHERE id=%s", (photo_id,)
    )
    assert cursor.fetchone() == (
        "finalized",
        f"images/{household_id}/plate_after/{photo_id}/calendar",
    )
    assert deletes.count(original_key) == 2 and deletes.count(other_key) == 1
    s3.get_object.assert_called_once()
    s3.put_object.assert_called_once()
print("MySQL meal photo cleanup: retry retains request and continues past the blocked row.")

deadline_day = calendar_for(unanswered)
assert deadline_day.status == "taste_unknown" and deadline_day.meal_status == "confirmed"
assert deadline_day.image_id == UUID(photo_id)
assert calendar_for(eaten).image_id is None
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        """
        INSERT INTO child_meal_source
            (household_id, child_id, kind, institution_name, source_id, version, updated_at)
        VALUES (%s, %s, 'daycare', 'Smoke school', 'photo:Smoke school', 1, UTC_TIMESTAMP(6))
        """,
        (household_id, unanswered),
    )
    lunch_items = json.dumps([{"menu": "현미밥", "allergy_numbers": None}])
    cursor.executemany(
        """
        INSERT INTO school_meal
            (household_id, source_id, meal_date, meal, items, confirmed_empty,
             confirming_job_id, confirmed_at)
        VALUES (%s, %s, %s, %s, %s, 0, %s, UTC_TIMESTAMP(6))
        """,
        [
            (household_id, school, meal_date, meal, lunch_items, source_id)
            for school, meal in (
                ("photo:Smoke school", "lunch"),
                ("photo:Smoke school", "dinner"),
                ("photo:Other school", "lunch"),
            )
        ],
    )
    cursor.execute("UPDATE household_image SET status='deleting' WHERE id=%s", (photo_id,))

assert calendar_for(unanswered).image_id is None
summary = get_weekly_balance(
    UUID(household_id),
    Response(),
    member,
    WeeklyBalanceQuery(child_id=UUID(unanswered), week_start=meal_date),
)
assert summary.recorded_meals == 2
assert summary.school_lunch.food_groups == {"곡류": 1}
assert summary.dinner.food_groups == {"채소": 1}
print("MySQL meal views: child scope, finalized photo visibility and split weekly totals verified.")

atomic_job, atomic_photo = str(uuid4()), str(uuid4())
atomic_record = {**records[first], "date": "2040-02-01"}
atomic_record["record_key"] = json.dumps([household_id, first, atomic_record["date"], "dinner"])


def fail_cleanup_reservation(cursor, **kwargs):
    enqueue_meal_photo_cleanup(cursor, **kwargs)
    cursor.execute("INSERT INTO no_such_cleanup_table VALUES (1)")


with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        """
        INSERT INTO household_image
            (id, household_id, uploaded_by, image_type, status, original_object_key,
             created_at, updated_at)
        VALUES (%s, %s, %s, 'plate_after', 'stored', %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
        """,
        (atomic_photo, household_id, user_id, f"images/smoke/{atomic_photo}"),
    )
    with patch(
        "app.db.meal_records.enqueue_meal_photo_cleanup", side_effect=fail_cleanup_reservation
    ):
        try:
            save_meal_record(
                atomic_record,
                atomic_job,
                photo_cleanup={atomic_photo: None},
                rejected_photo_ids=frozenset({atomic_photo}),
            )
        except ProgrammingError as error:
            assert error.args[0] == 1146
        else:
            raise AssertionError("A failed cleanup transaction must abort the meal record")
    cursor.execute("SELECT 1 FROM meal_record_write WHERE job_id=%s", (atomic_job,))
    assert cursor.fetchone() is None
    cursor.execute(
        "SELECT 1 FROM meal_record WHERE household_id=%s AND child_id=%s AND meal_date=%s",
        (household_id, first, atomic_record["date"]),
    )
    assert cursor.fetchone() is None
    cursor.execute("SELECT status FROM household_image WHERE id=%s", (atomic_photo,))
    assert cursor.fetchone() == ("stored",)
    cursor.execute("SELECT 1 FROM meal_photo_cleanup WHERE job_id=%s", (atomic_job,))
    assert cursor.fetchone() is None
    saved = save_meal_record(
        atomic_record,
        atomic_job,
        photo_cleanup={atomic_photo: None},
        rejected_photo_ids=frozenset({atomic_photo}),
    )
    cursor.execute("SELECT status FROM household_image WHERE id=%s", (atomic_photo,))
    assert cursor.fetchone() == ("deleting",)
    assert read_stored_plate_key(
        connection, household_id=UUID(household_id), image_id=UUID(atomic_photo)
    ) is None
    assert saved["revision"] == 1
    photo_replayed = (
        save_meal_record(
            atomic_record,
            atomic_job,
            photo_cleanup={atomic_photo: None},
            rejected_photo_ids=frozenset({atomic_photo}),
        ) == saved
    )
    assert photo_replayed
    cursor.execute(
        "SELECT image_id, calendar_crop FROM meal_photo_cleanup WHERE job_id=%s", (atomic_job,)
    )
    one_cleanup = cursor.fetchall() == ((atomic_photo, None),)
    assert one_cleanup
print("MySQL meal record: cleanup failure rolls back the record, reservation and visibility together.")

app.close()
print("MySQL meal expiry: late waits, stale versions, preserved records and repeat runs verified.")

print(
    "ONEEAT_EVAL "
    + json.dumps(
        {
            "suite": "dinner",
            "metrics": {
                "record_replay": {
                    "original": original_replayed and revision_unchanged,
                    "correction": correction_replayed and revision_unchanged,
                    "photo_cleanup": photo_replayed and one_cleanup,
                },
                "worker_resume": {
                    "meal_with_photo_step": after_meal["pending_input"]["type"]
                    == "submit_plate_image",
                    "skip_photo": after_photo["pending_input"]["type"] == "confirm_taste",
                    "taste": (
                        after_taste["status"] == "completed"
                        and records[first]["tasted_knowingly"] is True
                    ),
                    "meal_not_eaten": (
                        after_not_eaten["status"] == "completed"
                        and records[second]["status"] == "not_eaten"
                    ),
                },
            },
        }
    )
)


with open_mysql() as connection, closing(connection.cursor()) as cursor:
    items = shopping.list_items(connection, household_id, before=None, limit=10)
    item, = [entry for entry in items if entry["plan_id"] == plan["plan_id"]]
    assert (item["ingredient_id"], item["need_min"], item["need_max"]) == ("onion", 80, 100)
    assert shopping.list_items(connection, empty_household, before=None, limit=10) == []
    changed = shopping.update_item(connection, household_id, item["item_id"], purchased=True, expected_version=1)
    assert changed["purchased"] is True and changed["version"] == 2
    try:
        shopping.update_item(connection, household_id, item["item_id"], purchased=False, expected_version=1)
    except shopping.VersionConflict:
        pass
    else:
        raise AssertionError("A stale shopping version must be rejected")
    try:
        shopping.request_partner_link(connection, household_id, item["item_id"])
    except shopping.PartnerConsentRequired:
        pass
    else:
        raise AssertionError("Partner mock requires consent")
    cursor.execute(
        "INSERT INTO household_consent_history (household_id, version, service_use, allergy_sensitive_data, "
        "product_improvement, partner_display, changed_by, changed_at, policy_version) "
        "VALUES (%s, 2, 1, 0, 0, 1, %s, UTC_TIMESTAMP(6), 'ci')",
        (household_id, user_id),
    )
    event_id = shopping.request_partner_link(connection, household_id, item["item_id"])
    cursor.execute("SELECT item_id FROM shopping_partner_request WHERE id = %s", (event_id,))
    assert cursor.fetchone() == (item["item_id"],)
print("MySQL shopping: approval created one item, purchase versions enforced, partner request consent checked.")
