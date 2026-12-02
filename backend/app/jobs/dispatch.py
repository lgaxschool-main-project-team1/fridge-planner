import sys
from collections.abc import Callable
from contextlib import closing

from pymysql.connections import Connection

from app.db.connection import open_mysql
from app.worker.config import JOB_QUEUE, JOB_TASK, create_app

_SELECT_PENDING_JOBS = """
SELECT id
FROM agent_job
WHERE (graph = 'dinner_plan' AND status IN ('queued', 'resuming'))
   OR (graph = 'meal_record' AND status = 'resuming')
ORDER BY updated_at, id
LIMIT %s
"""


def publish_job(job_id: str) -> None:
    """Publish a committed job ID to the worker queue."""
    with create_app() as app:
        app.send_task(JOB_TASK, args=[job_id], queue=JOB_QUEUE)


def dispatch_pending_jobs(
    connection: Connection,
    *,
    publish: Callable[[str], None],
    limit: int = 50,
) -> int:
    """Publish IDs for jobs ready to start or resume."""
    if limit < 1:
        raise ValueError("limit must be positive")

    with closing(connection.cursor()) as cursor:
        cursor.execute(_SELECT_PENDING_JOBS, (limit,))
        job_ids = [job_id for (job_id,) in cursor.fetchall()]

    sent = 0
    for job_id in job_ids:
        publish(job_id)
        sent += 1

    return sent


def main() -> int:
    """Publish one batch; rerun to retry jobs still waiting for a worker."""
    try:
        with create_app() as app, open_mysql() as connection:

            def publish(job_id: str) -> None:
                app.send_task(JOB_TASK, args=[job_id], queue=JOB_QUEUE)

            sent = dispatch_pending_jobs(connection, publish=publish)
    except Exception as error:
        print(f"Job dispatch failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(f"Published {sent} job notification(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
