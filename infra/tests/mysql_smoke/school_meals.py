"""Verify graph C meal storage against disposable MySQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from fastapi import Response
from pymysql.err import OperationalError

from app.api import school_meals
from app.api.auth import AuthenticatedUser, HouseholdMembership
from app.db.connection import open_mysql
from app.db import school_meals as school_store
from app.db.households.meal_source import (
    MealSource,
    MealSourceVersionConflict,
    update_child_meal_source,
)
from app.db.school_meals import SchoolMealSaveConflict, retry_schedule_cleanup, save_school_meals
from app.jobs.cleanup_meal_photos import cleanup_meal_photos
from app.jobs.reader import read_mysql_job_summary
from app.jobs.worker_claim import ClaimedJob
from app.worker.tools_factory import tools_for_job

# Two children of the smoke household: siblings may attend different institutions.
CHILD, SIBLING = str(uuid4()), str(uuid4())


def update_meal_source(connection, *, child_id: str = CHILD, **kwargs):
    return update_child_meal_source(connection, child_id=child_id, **kwargs)


def verify_meal_source(household: str, actor: str, job_id: str) -> None:
    source = MealSource("kindergarten", "스모크 유치원", "photo:스모크 유치원")
    meal_date = "2026-12-01"
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            "UPDATE agent_job SET accepted_at = UTC_TIMESTAMP(6) WHERE id = %s", (job_id,)
        )
    assert (
        save_school_meals(
            source.source_id,
            [
                {
                    "source_id": source.source_id,
                    "date": meal_date,
                    "meal": "lunch",
                    "confirmed": True,
                    "items": [{"menu": "현미밥", "allergy_numbers": None}],
                },
                *[
                    {
                        "source_id": source.source_id,
                        "date": meal_date,
                        "meal": meal,
                        "confirmed": True,
                        "confirmed_empty": True,
                        "items": [],
                    }
                    for meal in ("dinner", "snack", "pm_snack", "am_snack")
                ],
            ],
            job_id,
        )
        == 5
    )
    dinner = tools_for_job(ClaimedJob(str(uuid4()), household, "dinner_plan", 1, {}))
    assert dinner.load_menu_context(household, meal_date)["school_schedules"] == []

    with open_mysql() as connection:
        assert update_meal_source(
            connection, household_id=household, user_id=actor, expected_version=0, source=source
        ) == (1, source)
    context = dinner.load_menu_context(household, meal_date)
    assert context["school_source_id"] == source.source_id
    assert len(context["school_schedules"]) == 1
    assert context["school_schedules"][0]["items"][0]["menu"] == "현미밥"
    member = AuthenticatedUser(actor, frozenset({household}))
    response = Response()
    query = school_meals.SchoolMealQuery(child_id=CHILD, start=meal_date, end=meal_date)
    result = school_meals.list_school_meals(UUID(household), response, member, query)
    assert result.source_id == source.source_id
    assert [item.meal for item in result.items] == [
        "am_snack",
        "lunch",
        "pm_snack",
        "snack",
        "dinner",
    ]
    assert result.items[-1].confirmed_empty and result.items[-1].items == []
    assert result.items[1].items[0].allergy_numbers is None
    lunch_only = school_meals.list_school_meals(
        UUID(household),
        Response(),
        member,
        school_meals.SchoolMealQuery(child_id=CHILD, start=meal_date, end=meal_date, meal="lunch"),
    )
    assert lunch_only.items == [result.items[1]]
    # The sibling has no source yet: the first child's lunch is not shown for them.
    sibling_query = school_meals.SchoolMealQuery(child_id=SIBLING, start=meal_date, end=meal_date)
    sibling = school_meals.list_school_meals(UUID(household), Response(), member, sibling_query)
    assert sibling.source_id is None and sibling.items == []
    # Graph A keeps the sibling without a source, so their lunch counts as unknown.
    sources = dinner.load_menu_context(household, meal_date)["school_sources"]
    assert [(row["child_id"], row["source_id"]) for row in sources] == [
        (CHILD, source.source_id),
        (SIBLING, None),
    ]
    daycare = MealSource("daycare", "스모크 어린이집", "photo:스모크 어린이집")
    with open_mysql() as connection:
        assert update_meal_source(
            connection,
            child_id=SIBLING,
            household_id=household,
            user_id=actor,
            expected_version=0,
            source=daycare,
        ) == (1, daycare)
    sibling = school_meals.list_school_meals(UUID(household), Response(), member, sibling_query)
    assert sibling.source_id == daycare.source_id and sibling.items == []
    sources = dinner.load_menu_context(household, meal_date)["school_sources"]
    assert [(row["child_id"], row["source_id"]) for row in sources] == [
        (CHILD, source.source_id),
        (SIBLING, daycare.source_id),
    ]
    assert [len(row["schedules"]) for row in sources] == [1, 0]

    ready = Barrier(2)

    def replace_source(name: str) -> int | None:
        changed = MealSource("kindergarten", name, f"photo:{name}")
        ready.wait(timeout=15)
        with open_mysql() as connection:
            try:
                version, _ = update_meal_source(
                    connection,
                    household_id=household,
                    user_id=actor,
                    expected_version=1,
                    source=changed,
                )
            except MealSourceVersionConflict:
                return None
        return version

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(replace_source, ("다른 유치원", "새 유치원"))) == {None, 2}
    assert dinner.load_menu_context(household, meal_date)["school_schedules"] == []
    changed_result = school_meals.list_school_meals(UUID(household), Response(), member, query)
    assert changed_result.source_id != source.source_id and changed_result.items == []
    print("MySQL meal source: saved photo lunch, source switch, concurrent version guard verified.")
    print("MySQL meal source: each child reads its own institution in lists and graph A.")
    print("MySQL school meal list: source, meal order, filter and confirmed empty verified.")


def verify_photo_import() -> None:
    home = uuid4()
    household = str(home)
    actor, image_id, key = str(uuid4()), uuid4(), str(uuid4())
    user = AuthenticatedUser(
        actor, frozenset({household}), (HouseholdMembership(household, "parent"),)
    )
    request = school_meals.SchoolMealPhotoImport(
        source_type="photo", child_id=CHILD, institution_name="스모크 유치원", image_id=image_id
    )

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (actor,))
        cursor.execute(
            "INSERT INTO household (id, display_name) VALUES (%s, 'Photo smoke')", (household,)
        )
        cursor.execute(
            "INSERT INTO household_membership (household_id, user_id, role) "
            "VALUES (%s, %s, 'parent')",
            (household, actor),
        )
        cursor.execute(
            """
            INSERT INTO household_consent_history
                (household_id, version, service_use, allergy_sensitive_data, product_improvement,
                 partner_display, changed_by, changed_at, policy_version)
            VALUES (%s, 1, 1, 0, 0, 0, %s, UTC_TIMESTAMP(6), 'ci')
            """,
            (household, actor),
        )
        cursor.execute(
            "INSERT INTO household_profile (household_id, version, profile) VALUES (%s, 1, %s)",
            (
                household,
                json.dumps(
                    {
                        "members": [
                            {"member_id": CHILD, "kind": "child"},
                            {"member_id": SIBLING, "kind": "child"},
                        ]
                    }
                ),
            ),
        )

    with (
        patch.dict("os.environ", {"ONEEAT_JOB_READER": "mysql"}),
        patch.object(school_meals, "publish_job") as publish,
    ):
        missing = school_meals.start_school_meal_import(home, request, Response(), user, key)
        assert missing.status_code == 404
        publish.assert_not_called()

        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                INSERT INTO household_image (id, household_id, uploaded_by, image_type,
                    status, original_object_key, created_at, updated_at)
                VALUES (%s, %s, %s, 'meal_schedule', 'stored', %s,
                        UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
                """,
                (str(image_id), household, actor, f"photo-import-smoke/{image_id}"),
            )

        distinct_keys = [key, str(uuid4()), str(uuid4())]
        ready = Barrier(len(distinct_keys))

        def import_photo(request_key):
            ready.wait(timeout=15)
            return school_meals.start_school_meal_import(home, request, Response(), user, request_key)

        with ThreadPoolExecutor(max_workers=len(distinct_keys)) as executor:
            accepted, second, third = executor.map(import_photo, distinct_keys)
        assert accepted == second == third
        publish.assert_called_once_with(accepted.job_id)

        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT graph, status, request_payload FROM agent_job WHERE id = %s",
                (accepted.job_id,),
            )
            graph, status, payload = cursor.fetchone()
            assert (graph, status) == ("school_meal", "queued")
            assert json.loads(payload)["image_id"] == str(image_id)

        verify_meal_source(household, actor, accepted.job_id)

        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                "UPDATE household_image SET status = 'deleted' WHERE id = %s", (str(image_id),)
            )

        replay = school_meals.start_school_meal_import(home, request, Response(), user, key)
        assert replay == accepted
        changed = request.model_copy(update={"institution_name": "다른 유치원"})
        conflict = school_meals.start_school_meal_import(home, changed, Response(), user, key)
        assert conflict.status_code == 409
        publish.assert_called_once_with(accepted.job_id)

    print("MySQL school meal photo import: concurrent request keys shared one job and one publication.")
    verify_elementary_photo_import(home, user)


def verify_elementary_photo_import(home: UUID, user: AuthenticatedUser) -> None:
    household, actor = str(home), user.user_id
    image_id, key = uuid4(), str(uuid4())
    source = MealSource("elementary_school", "스모크 초등학교", "neis:B10:1234567")
    meal_date = "2026-12-02"
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        update_meal_source(
            connection,
            household_id=household,
            user_id=actor,
            expected_version=2,
            source=source,
        )
        cursor.execute(
            """
            INSERT INTO household_image (id, household_id, uploaded_by, image_type,
                status, original_object_key, created_at, updated_at)
            VALUES (%s, %s, %s, 'meal_schedule', 'stored', %s,
                    UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """,
            (str(image_id), household, actor, f"photo-import-smoke/{image_id}"),
        )

    request = school_meals.SchoolMealPhotoImport(
        source_type="photo",
        child_id=CHILD,
        institution_name=source.institution_name,
        image_id=image_id,
    )
    with (
        patch.dict("os.environ", {"ONEEAT_JOB_READER": "mysql"}),
        patch.object(school_meals, "publish_job") as publish,
    ):
        wrong_school = request.model_copy(update={"institution_name": "다른 초등학교"})
        assert (
            school_meals.start_school_meal_import(
                home, wrong_school, Response(), user, key
            ).status_code
            == 409
        )
        publish.assert_not_called()
        accepted = school_meals.start_school_meal_import(home, request, Response(), user, key)
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT request_payload FROM agent_job WHERE id = %s",
                (accepted.job_id,),
            )
            payload = json.loads(cursor.fetchone()[0])
            assert payload == {
                "source_type": "photo",
                "source_id": source.source_id,
                "image_id": str(image_id),
            }
            cursor.execute(
                "UPDATE agent_job SET accepted_at = UTC_TIMESTAMP(6) WHERE id = %s",
                (accepted.job_id,),
            )
        assert (
            save_school_meals(
                payload["source_id"],
                [
                    {
                        "source_id": payload["source_id"],
                        "date": meal_date,
                        "meal": "lunch",
                        "confirmed": True,
                        "items": [{"menu": "보리밥", "allergy_numbers": None}],
                    }
                ],
                accepted.job_id,
            )
            == 1
        )
        dinner = tools_for_job(ClaimedJob(str(uuid4()), household, "dinner_plan", 1, {}))
        context = dinner.load_menu_context(household, meal_date)
        assert context["school_source_id"] == source.source_id
        assert context["school_schedules"][0]["items"][0]["menu"] == "보리밥"

        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            update_meal_source(
                connection,
                household_id=household,
                user_id=actor,
                expected_version=3,
                source=MealSource("elementary_school", "다른 초등학교", "neis:B10:7654321"),
            )
            cursor.execute(
                "UPDATE household_image SET status = 'deleted' WHERE id = %s",
                (str(image_id),),
            )
        assert (
            school_meals.start_school_meal_import(home, request, Response(), user, key) == accepted
        )
        publish.assert_called_once_with(accepted.job_id)
        assert dinner.load_menu_context(household, meal_date)["school_schedules"] == []

    print("MySQL elementary meal photo: school key, dinner lookup and replay verified.")
    verify_neis_import(home, user)


def verify_neis_import(home: UUID, user: AuthenticatedUser) -> None:
    house = str(home)
    request = school_meals.SchoolMealNeisImport(
        source_type="neis", child_id=CHILD, start="2026-12-01", end="2026-12-31"
    )
    key = str(uuid4())
    with (
        patch.dict("os.environ", {"ONEEAT_JOB_READER": "mysql"}),
        patch.object(school_meals, "publish_job") as publish,
    ):
        accepted = school_meals.start_school_meal_import(home, request, Response(), user, key)
        assert school_meals.start_school_meal_import(
            home, request, Response(), user, str(uuid4())
        ) == accepted
        publish.assert_called_once_with(accepted.job_id)
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT graph, status, request_payload FROM agent_job WHERE id = %s",
                (accepted.job_id,),
            )
            graph, status, payload = cursor.fetchone()
            assert (graph, status) == ("school_meal", "queued")
            assert json.loads(payload) == {
                **request.model_dump(exclude={"child_id"}),
                "source_id": "neis:B10:7654321",
            }
            cursor.execute(
                "UPDATE agent_job SET status = 'done' WHERE id = %s", (accepted.job_id,)
            )
        replacement = school_meals.start_school_meal_import(
            home, request, Response(), user, str(uuid4())
        )
        assert replacement.job_id != accepted.job_id
        with open_mysql() as connection:
            update_meal_source(
                connection,
                household_id=house,
                user_id=user.user_id,
                expected_version=4,
                source=MealSource("daycare", "새 어린이집", "photo:새 어린이집"),
            )

        assert (
            school_meals.start_school_meal_import(home, request, Response(), user, key) == accepted
        )
        changed_dates = request.model_copy(update={"end": "2026-12-30"})
        assert (
            school_meals.start_school_meal_import(
                home, changed_dates, Response(), user, key
            ).status_code
            == 409
        )
        assert (
            school_meals.start_school_meal_import(
                home, request, Response(), user, str(uuid4())
            ).status_code
            == 409
        )
        assert [entry.args[0] for entry in publish.call_args_list] == [
            accepted.job_id, replacement.job_id,
        ]
    print("MySQL NEIS import: active job reused; terminal job allowed a new registration.")


def main() -> None:
    verify_photo_import()
    household, other_household = str(uuid4()), str(uuid4())
    first, replacement, other_job, delayed, same_time, unconfirmed = (
        str(uuid4()) for _ in range(6)
    )
    photo_job, deferred_job = str(uuid4()), str(uuid4())
    earlier = datetime.fromisoformat("2026-12-01T10:00:00")
    latest = datetime.fromisoformat("2026-12-01T10:05:00")
    source = "neis:TEST:SCHOOL"
    ready = Barrier(2)

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.executemany(
            """
            INSERT INTO agent_job (
                id, household_id, created_by, graph, accepted_at, created_at, updated_at
            )
            VALUES (%s, %s, %s, 'school_meal', %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """,
            [
                (job, home, str(uuid4()), accepted)
                for job, home, accepted in (
                    (first, household, earlier),
                    (replacement, household, latest),
                    (other_job, other_household, earlier),
                    (delayed, household, earlier),
                    (same_time, household, latest),
                    (unconfirmed, household, None),
                    (photo_job, household, latest),
                    (deferred_job, household, None),
                )
            ],
        )

    def meal(menu: str) -> list[dict]:
        return [
            {
                "source_id": source,
                "date": "2026-12-01",
                "meal": "lunch",
                "confirmed": True,
                "items": [{"menu": menu, "allergy_numbers": None}],
            }
        ]

    def concurrent_save(_attempt: int) -> int:
        ready.wait(timeout=15)
        return save_school_meals(source, meal("현미밥"), first)

    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(concurrent_save, range(2)))
    assert counts == [1, 1], counts

    assert save_school_meals(source, meal("보리밥"), replacement) == 1
    assert save_school_meals(source, meal("현미밥"), first) == 1
    assert save_school_meals(source, meal("잡곡밥"), other_job) == 1
    assert save_school_meals(source, meal("늦게 저장한 메뉴"), delayed) == 0
    assert save_school_meals(source, meal("확인 시각이 같은 메뉴"), same_time) == 0

    assert save_school_meals(source, meal("늦게 저장한 메뉴"), delayed) == 0

    try:
        save_school_meals(source, meal("미확인 메뉴"), unconfirmed)
    except ValueError as error:
        assert str(error) == "School meal job has no accepted confirmation time"
    else:
        raise AssertionError("A job without confirmation time was saved")

    try:
        save_school_meals(source, meal("다른 메뉴"), first)
    except SchoolMealSaveConflict:
        pass
    else:
        raise AssertionError("An already saved job accepted a different payload")

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT household_id, items, confirming_job_id, confirmed_at FROM school_meal
            WHERE source_id = %s AND household_id IN (%s, %s)
            """,
            (source, household, other_household),
        )
        saved = {
            home: (json.loads(items), job, accepted)
            for home, items, job, accepted in cursor.fetchall()
        }
        assert saved == {
            household: (
                [{"menu": "보리밥", "allergy_numbers": None}],
                replacement,
                latest,
            ),
            other_household: (
                [{"menu": "잡곡밥", "allergy_numbers": None}],
                other_job,
                earlier,
            ),
        }
        cursor.execute(
            "SELECT COUNT(*) FROM school_meal_save WHERE job_id IN (%s, %s, %s, %s, %s, %s)",
            (first, replacement, other_job, delayed, same_time, unconfirmed),
        )
        assert cursor.fetchone() == (5,)

    print("MySQL school meals: late or equal-time confirmations did not replace newer meals.")
    print(
        "MySQL school meals: concurrent replay, replacement, household isolation and null verified."
    )

    photo_source = "photo:TM-02"
    photo_rows = [
        {**meal("시험 메뉴")[0], "source_id": photo_source, "meal": meal_type}
        for meal_type in ("lunch", "dinner", "snack")
    ]
    image_id, foreign_image, fridge_image, deferred_image = (str(uuid4()) for _ in range(4))
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute("SELECT id FROM app_user ORDER BY id LIMIT 1")
        (uploader,) = cursor.fetchone()
        cursor.executemany(
            "INSERT INTO household (id, display_name) VALUES (%s, %s)",
            [(household, "Photo cleanup"), (other_household, "Foreign photo")],
        )
        for image, home, kind in (
            (image_id, household, "meal_schedule"),
            (deferred_image, household, "meal_schedule"),
            (foreign_image, other_household, "meal_schedule"),
            (fridge_image, household, "fridge"),
        ):
            cursor.execute(
                """
                INSERT INTO household_image
                    (id, household_id, uploaded_by, image_type, status, original_object_key,
                     created_at, updated_at)
                VALUES (%s, %s, %s, %s, 'stored', %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
                """,
                (image, home, uploader, kind, f"images/{home}/{kind}/{image}/original"),
            )

        enqueue = school_store._enqueue_schedule_photo_cleanup

        def fail_after_enqueue(*args):
            enqueue(*args)
            raise OperationalError(1146)

        with patch.object(school_store, "_enqueue_schedule_photo_cleanup", fail_after_enqueue):
            try:
                save_school_meals(
                    photo_source, photo_rows, photo_job, cleanup_image_ids=[image_id]
                )
            except OperationalError as error:
                assert error.args == (1146,)
            else:
                raise AssertionError("Failed reservation should roll back the whole save")
        for table, key in (
            ("school_meal", "confirming_job_id"),
            ("school_meal_save", "job_id"),
            ("meal_photo_cleanup", "job_id"),
        ):
            cursor.execute(f"SELECT COUNT(*) FROM {table} WHERE {key} = %s", (photo_job,))
            assert cursor.fetchone() == (0,)

        images = ["invalid", image_id, foreign_image, fridge_image]
        for _ in range(2):
            assert save_school_meals(
                photo_source, photo_rows, photo_job, cleanup_image_ids=images
            ) == 3
        cursor.execute(
            "SELECT image_id, image_type FROM meal_photo_cleanup WHERE job_id = %s",
            (photo_job,),
        )
        assert cursor.fetchall() == ((image_id, "meal_schedule"),)
        cursor.execute(
            "SELECT meal FROM school_meal WHERE confirming_job_id = %s ORDER BY meal",
            (photo_job,),
        )
        assert cursor.fetchall() == (("dinner",), ("lunch",), ("snack",))

        cursor.execute(
            "UPDATE meal_photo_cleanup SET next_attempt_at='2000-01-01 00:00:00' WHERE job_id=%s",
            (photo_job,),
        )
        s3 = Mock()
        s3.delete_object.side_effect = [OSError("synthetic S3 outage"), {}]
        assert cleanup_meal_photos(connection, s3=s3, bucket="smoke", limit=1) == (0, 1)
        cursor.execute("SELECT status FROM household_image WHERE id=%s", (image_id,))
        assert cursor.fetchone() == ("deleting",)
        cursor.execute(
            "UPDATE meal_photo_cleanup SET next_attempt_at='2000-01-01 00:00:00' WHERE job_id=%s",
            (photo_job,),
        )
        assert cleanup_meal_photos(connection, s3=s3, bucket="smoke", limit=1) == (1, 0)
        cursor.execute("SELECT COUNT(*) FROM meal_photo_cleanup WHERE job_id=%s", (photo_job,))
        assert cursor.fetchone() == (0,)
        assert s3.delete_object.call_count == 2
        s3.put_object.assert_not_called()
        s3.get_object.assert_not_called()
        cursor.execute("SELECT status FROM household_image WHERE id=%s", (image_id,))
        assert cursor.fetchone() == ("deleted",)
        deferred_result = {
            "status": "held",
            "reason": "schedule_unreadable",
            "cleanup_status": "deferred",
            "cleanup_pending_image_ids": [deferred_image],
        }
        cursor.execute(
            "UPDATE agent_job SET status='done', result_status='held', result=%s WHERE id=%s",
            (json.dumps(deferred_result), deferred_job),
        )
        before = read_mysql_job_summary(connection, deferred_job, household)
        assert before["result"] == deferred_result
        retry_schedule_cleanup(connection, UUID(deferred_job))
        queued = read_mysql_job_summary(connection, deferred_job, household)
        assert queued["result"]["cleanup_status"] == "queued"
        assert queued["result"]["cleanup_pending_image_ids"] == [deferred_image]
        cursor.execute(
            "UPDATE meal_photo_cleanup SET next_attempt_at='2000-01-01 00:00:00' WHERE job_id=%s",
            (deferred_job,),
        )
        assert cleanup_meal_photos(connection, s3=Mock(), bucket="smoke", limit=1) == (1, 0)
        cursor.execute("SELECT status FROM household_image WHERE id=%s", (deferred_image,))
        assert cursor.fetchone() == ("deleted",)
        completed = read_mysql_job_summary(connection, deferred_job, household)
        assert completed["result"] == {
            **deferred_result, "cleanup_status": "completed", "cleanup_pending_image_ids": []
        }
        assert completed["version"] == before["version"]
    print("MySQL schedule photo cleanup: atomic save, scope, replay and S3 retry verified.")
    print("MySQL schedule photo cleanup: deferred job moved through queued to completed.")


    print("MySQL school meals: photo lunch, dinner and snack stored separately.")


if __name__ == "__main__":
    main()
