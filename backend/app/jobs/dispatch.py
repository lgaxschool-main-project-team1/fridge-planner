import logging
import sys
from collections.abc import Callable
from contextlib import closing

from kombu.exceptions import OperationalError
from pymysql.connections import Connection

from app.db.connection import open_mysql
from app.worker.config import JOB_QUEUE, JOB_TASK, create_app

logger = logging.getLogger(__name__)

_AUTO_DISPATCH_LIMIT = 50
_WARNING_ATTEMPT_COUNT = 5
_AUTO_DISPATCH_FILTER = """
status IN ('queued', 'resuming')
AND graph IN ('dinner_plan', 'meal_record', 'school_meal', 'monthly_report', 'stock_scan',
            'stock_video')
AND updated_at <= UTC_TIMESTAMP(6) - INTERVAL 2 MINUTE
AND (next_dispatch_at IS NULL OR next_dispatch_at <= UTC_TIMESTAMP(6))
"""
_SELECT_STALE_JOBS = f"""
SELECT id, version, dispatch_attempt_count
FROM agent_job
WHERE {_AUTO_DISPATCH_FILTER}
ORDER BY COALESCE(next_dispatch_at, updated_at), id
LIMIT %s
"""
_RESERVE_DISPATCH = f"""
UPDATE agent_job
SET next_dispatch_at = UTC_TIMESTAMP(6) + INTERVAL 5 MINUTE,
    dispatch_attempt_count = dispatch_attempt_count + 1
WHERE id = %s AND version = %s AND dispatch_attempt_count = %s AND {_AUTO_DISPATCH_FILTER}
"""

_SELECT_PENDING_JOBS = """
SELECT id
FROM agent_job
WHERE (graph = 'dinner_plan' AND status IN ('queued', 'resuming'))
   OR (graph = 'meal_record' AND status = 'resuming')
   OR (graph = 'monthly_report' AND status = 'queued')
   OR (graph IN ('stock_scan', 'stock_video') AND status = 'queued')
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


class DispatchBatchError(RuntimeError):
    """One or more job notifications failed during an otherwise completed batch."""


def dispatch_stale_jobs(
    connection: Connection,
    *,
    publish: Callable[[str], None],
) -> int:
    """Reserve and publish one batch without changing the job state or version."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(_SELECT_STALE_JOBS, (_AUTO_DISPATCH_LIMIT,))
        candidates = cursor.fetchall()

    sent = failed = 0
    for job_id, version, previous_attempts in candidates:
        with closing(connection.cursor()) as cursor:
            if cursor.execute(_RESERVE_DISPATCH, (job_id, version, previous_attempts)) != 1:
                continue
        connection.commit()
        if previous_attempts + 1 == _WARNING_ATTEMPT_COUNT:
            logger.warning(
                "Job still unclaimed after automatic redispatch job_id=%s attempts=%s",
                job_id,
                _WARNING_ATTEMPT_COUNT,
            )
        try:
            publish(job_id)
        except (OperationalError, OSError):
            # A broker connection failure is likely to affect the whole batch.
            raise
        except Exception as error:
            print(
                f"Job notification failed for {job_id} ({type(error).__name__}).",
                file=sys.stderr,
            )
            failed += 1
        else:
            sent += 1
    if failed:
        raise DispatchBatchError(f"Published {sent} job notification(s), {failed} failed.")
    return sent


def main() -> int:
    """Publish one batch; rerun to retry jobs still waiting for a worker."""
    args = sys.argv[1:]
    if args not in ([], ["--auto"]):
        print("usage: python -m app.jobs.dispatch [--auto]", file=sys.stderr)
        return 2
    dispatch = dispatch_stale_jobs if args else dispatch_pending_jobs
    try:
        with create_app() as app, open_mysql() as connection:

            def publish(job_id: str) -> None:
                app.send_task(JOB_TASK, args=[job_id], queue=JOB_QUEUE)

            sent = dispatch(connection, publish=publish)
    except DispatchBatchError as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Job dispatch failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(f"Published {sent} job notification(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
