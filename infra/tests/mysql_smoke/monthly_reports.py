"""Verify a parent demo report is saved once and runs through Graph D."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from threading import Barrier
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.households.household import create_household_once
from app.db.monthly_reports import read_monthly_reports, start_monthly_report
from app.worker.config import JOB_TASK, create_app
from app.worker.tasks import register_job_task
from app.worker.tools_factory import tools_for_job

user_id, child_id = str(uuid4()), str(uuid4())
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))
    household_id = create_household_once(
        connection, user_id=user_id, display_name="CI 리포트", request_key=uuid4()
    )
    cursor.execute(
        "INSERT INTO household_profile (household_id, version, profile) "
        "VALUES (%s, 1, JSON_OBJECT('members', JSON_ARRAY(JSON_OBJECT('member_id', %s, 'kind', 'child'))))",
        (household_id, child_id),
    )

def start_concurrently():
    ready = Barrier(2)

    def queue_report(_):
        with open_mysql() as connection:
            ready.wait(timeout=15)
            return start_monthly_report(
                connection, household_id=household_id, user_id=user_id,
                child_id=child_id, month=date(2026, 10, 1), as_of=None,
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        starts = list(executor.map(queue_report, range(2)))
    job_id = starts[0][0]
    assert starts[1][0] == job_id and sum(created for _, created in starts) == 1
    return job_id


failed_job_id = start_concurrently()
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("UPDATE agent_job SET status = 'failed' WHERE id = %s", (failed_job_id,))
    assert read_monthly_reports(connection, household_id=household_id) == []

job_id = start_concurrently()
assert job_id != failed_job_id
with create_app() as app:
    register_job_task(app, tools_for_job=tools_for_job)
    app.tasks[JOB_TASK].apply(args=[job_id], throw=True)

with open_mysql() as connection:
    assert start_monthly_report(
        connection, household_id=household_id, user_id=user_id, child_id=child_id,
        month=date(2026, 10, 1), as_of=None,
    ) == (job_id, False)
    rows = read_monthly_reports(connection, household_id=household_id)
    assert [row["report_id"] for row in rows] == [job_id], rows
    detail, = read_monthly_reports(connection, household_id=household_id, report_id=job_id)
    assert detail["report"]["complete"] is True
    assert detail["report"]["data_source"] == "mock"
    assert detail["report"]["dinner"]["confirmed_meals"] > 0
    assert detail["report"]["dinner"]["unconfirmed_meals"] > 0
    assert read_monthly_reports(connection, household_id=str(uuid4()), report_id=job_id) == []

print("MySQL monthly reports: concurrent start reused one job; Graph D stored completed demo output.")
