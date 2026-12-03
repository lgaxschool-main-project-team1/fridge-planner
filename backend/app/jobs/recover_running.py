"""Inspect or recover a single job after its claiming Worker execution has ended."""

import argparse
import json
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from app.db.checkpointer import open_mysql_checkpointer
from app.db.connection import open_mysql
from app.graphs.recovery import RunningJob, recovery_point
from app.worker.config import create_app


@dataclass(frozen=True)
class RecoveryClaim:
    job: RunningJob
    hostname: str | None
    task_id: str | None
    claimed_at: datetime | None


def read_claim(connection, job_id: str) -> RecoveryClaim | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT graph, status, version, accepted_input, accepted_version, pending_type,
                   pending_payload, claimed_by, claimed_task_id, claimed_at
            FROM agent_job WHERE id = %s
            """,
            (job_id,),
        )
        row = cursor.fetchone()
    if row is None:
        return None
    graph, status, version, accepted, accepted_version, kind, pending, host, task, at = row
    return RecoveryClaim(
        RunningJob(
            job_id,
            graph,
            status,
            version,
            json.loads(accepted) if accepted is not None else None,
            accepted_version,
            kind,
            json.loads(pending) if pending is not None else None,
        ),
        host,
        task,
        at,
    )


class RecoveryRefused(ValueError):
    """A safe-to-display reason for refusing a recovery operation."""


def verify_inactive(claim: RecoveryClaim, confirmed_task: str, inspector) -> None:
    if (
        claim.job.status != "running"
        or not claim.hostname
        or not claim.claimed_at
        or not claim.task_id
        or claim.task_id != confirmed_task
    ):
        raise RecoveryRefused("확인한 태스크가 현재 running 선점 기록과 일치하지 않습니다.")
    active = inspector.active()
    if not active or any(not isinstance(tasks, list) for tasks in active.values()):
        raise RecoveryRefused("Worker active 조회를 확인할 수 없습니다.")
    if confirmed_task in _active_task_ids(active):
        raise RecoveryRefused("아직 실행 중인 태스크입니다.")


def _active_task_ids(active):
    for tasks in active.values():
        for task in tasks:
            if not isinstance(task, dict) or not isinstance(task.get("id"), str):
                raise RecoveryRefused("Worker active 조회 응답이 올바르지 않습니다.")
            yield task["id"]


def recover_claim(connection, claim: RecoveryClaim, *, checkpointer, fail: bool = False):
    point = recovery_point(claim.job, checkpointer=checkpointer)
    action = point["action"]
    if action == "manual" and not fail:
        return {**point, "updated": False}
    if action != "manual" and fail:
        raise RecoveryRefused("--fail은 manual 판정에만 사용할 수 있습니다.")
    if (
        claim.job.status != "running"
        or not claim.hostname
        or not claim.task_id
        or not claim.claimed_at
    ):
        raise RecoveryRefused("유효한 running 선점 기록이 필요합니다.")

    target = "failed" if action == "manual" else action
    terminal = target == "failed"
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            UPDATE agent_job
            SET status = %s, version = version + 1, updated_at = UTC_TIMESTAMP(6),
                claimed_by = NULL, claimed_task_id = NULL, claimed_at = NULL,
                next_dispatch_at = NULL,
                completed_at = IF(%s, UTC_TIMESTAMP(6), NULL),
                error_code = %s,
                pending_type = IF(%s, NULL, pending_type),
                pending_payload = IF(%s, NULL, pending_payload),
                accepted_input = IF(%s, NULL, accepted_input),
                accepted_version = IF(%s, NULL, accepted_version),
                accepted_by = IF(%s, NULL, accepted_by),
                accepted_at = IF(%s, NULL, accepted_at)
            WHERE id = %s AND status = 'running' AND version = %s
                AND claimed_by = %s AND claimed_task_id = %s AND claimed_at = %s
            """,
            (
                target,
                terminal,
                "WORKER_LOST" if terminal else None,
                terminal,
                terminal,
                terminal,
                terminal,
                terminal,
                terminal,
                claim.job.job_id,
                claim.job.version,
                claim.hostname,
                claim.task_id,
                claim.claimed_at,
            ),
        )
        changed = cursor.rowcount == 1
    connection.commit()
    return {**point, "target": target, "updated": changed}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_id", type=UUID)
    parser.add_argument(
        "--confirmed-stopped-task",
        metavar="TASK_ID",
        help=(
            "호스트 로그나 실행 기록으로 원래 Worker 프로세스 종료를 확인한 태스크 ID. "
            "Celery active 조회는 보조 확인이며 프로세스 종료 확인은 필수입니다."
        ),
    )
    parser.add_argument("--fail", action="store_true", help="manual 작업을 WORKER_LOST로 종료")
    args = parser.parse_args()
    if args.fail and not args.confirmed_stopped_task:
        parser.error("--fail에는 --confirmed-stopped-task가 필요합니다.")
    try:
        with open_mysql() as connection:
            claim = read_claim(connection, str(args.job_id))
            if claim is None:
                parser.error("작업을 찾을 수 없습니다.")
            if not args.confirmed_stopped_task:
                result = {
                    "status": claim.job.status,
                    "version": claim.job.version,
                    "claimed_by": claim.hostname,
                    "claimed_task_id": claim.task_id,
                    "claimed_at": (
                        claim.claimed_at.replace(tzinfo=timezone.utc).isoformat()
                        if claim.claimed_at
                        else None
                    ),
                }
            else:
                with create_app() as app:
                    verify_inactive(claim, args.confirmed_stopped_task, app.control.inspect())
                with open_mysql_checkpointer() as saver:
                    result = recover_claim(connection, claim, checkpointer=saver, fail=args.fail)
    except RecoveryRefused as error:
        print(f"작업 회수 거절: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"작업 회수 실패 ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return (
        0
        if result.get("updated", True) or result.get("action") == "manual" and not args.fail
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
