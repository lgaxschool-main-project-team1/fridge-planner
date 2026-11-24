from contextlib import closing

from .job_status import to_api_status

_SELECT_JOB_SUMMARY = """
SELECT id, graph, status, version, result_status
FROM agent_job
WHERE id = %s AND household_id = %s
"""


def read_mysql_job_summary(
    connection,
    job_id: str,
    authorized_household_id: str,
) -> dict[str, str | int | None] | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(_SELECT_JOB_SUMMARY, (job_id, authorized_household_id))
        row = cursor.fetchone()

    if row is None:
        return None

    stored_job_id, graph, status, version, result_status = row
    return {
        "job_id": stored_job_id,
        "graph": graph,
        "status": to_api_status(status),
        "version": version,
        "result_status": result_status,
    }
