import logging
import os
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pymysql.err import MySQLError

from .graphs.runner import InMemoryJobLedger
from .job_status import get_household_job_summary
from .mysql_connection import open_local_mysql
from .mysql_job_reader import read_mysql_job_summary

logger = logging.getLogger(__name__)

app = FastAPI(title="Fridge Planner API")
job_ledger = InMemoryJobLedger()


@app.get("/health")
def health() -> dict[str, str]:
    """Report API process liveness."""
    return {"status": "ok"}


def get_authorized_household_ids() -> frozenset[str] | None:
    """Replace with verified user memberships when authentication is connected."""
    return None


def job_error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": str(uuid4()),
            }
        },
        headers={"WWW-Authenticate": "Bearer"} if status_code == 401 else None,
    )


@app.get("/v1/households/{hid}/jobs/{job_id}", response_model=None)
def read_job(
    hid: str,
    job_id: str,
    authorized_household_ids: Annotated[
        frozenset[str] | None, Depends(get_authorized_household_ids)
    ],
) -> dict[str, str | int | None] | JSONResponse:
    if authorized_household_ids is None:
        return job_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.")

    if hid not in authorized_household_ids:
        return job_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.")

    if os.environ.get("ONEEAT_JOB_READER") == "mysql":
        try:
            with open_local_mysql() as connection:
                summary = read_mysql_job_summary(connection, job_id, hid)
        except (MySQLError, OSError):
            # Only store outages become 503. Missing settings (KeyError) and bad
            # stored data (ValueError) are bugs, so they stay loud as 500.
            logger.exception("job store unavailable")
            return job_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.")
    else:
        summary = get_household_job_summary(job_ledger, job_id, hid)

    if summary is None:
        return job_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.")

    return summary
