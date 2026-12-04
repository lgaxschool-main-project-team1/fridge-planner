"""Exercise running-job transitions with the real MySQL ledger and checkpointer."""

from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

from langgraph.types import Command

from app.db.checkpointer import open_mysql_checkpointer
from app.db.connection import open_mysql
from app.db.school_meals import save_school_meals
from app.graphs.registry import build_graph
from app.jobs.accept_response import accept_job_response
from app.jobs.outcome import save_job_outcome
from app.jobs.recover_running import read_claim, recover_claim
from app.jobs.worker_claim import take_queued_job
from app.jobs.worker_resume import take_resuming_job
from app.jobs.writer import WorkerClaim, create_queued_job

household = str(uuid4())
actor = str(uuid4())
owner = WorkerClaim("celery@smoke", str(uuid4()))
now = datetime.now(timezone.utc)


def make_running(connection, saver, *, graph_name, advance_checkpoint=False):
    job_id = create_queued_job(
        connection, household_id=household, created_by=actor, graph=graph_name
    )
    running = take_queued_job(connection, job_id, claim=owner)
    assert running is not None
    if graph_name != "meal_record":
        return running

    graph = build_graph(graph_name, None, checkpointer=saver)
    config = {"configurable": {"thread_id": job_id}}
    output = graph.invoke(
        {
            "child_id": str(uuid4()),
            "meal_date": "2026-12-03",
            "plan": {
                "status": "approved",
                "plan_id": str(uuid4()),
                "menu": {"name": "CI 메뉴"},
                "challenge_vegetable": "브로콜리",
            },
        },
        config,
    )
    first = output["__interrupt__"][0].value
    second = graph.invoke(
        Command(resume={"ate": True, "confirmed_by": {"id": actor, "role": "parent"}}),
        config,
    )["__interrupt__"][0].value
    assert first["kind"] == "confirm_meal"
    assert second["kind"] == "submit_plate_image"
    assert save_job_outcome(
        connection,
        running,
        status="waiting",
        pending_type=second["kind"],
        pending_payload={key: value for key, value in second.items() if key != "kind"},
    )
    assert accept_job_response(
        connection,
        job_id=job_id,
        household_id=household,
        pending_type=second["kind"],
        expected_version=running.version + 1,
        response_data={"image_id": None},
        actor_id=actor,
        actor_role="parent",
        request_time=now,
    )
    resumed = take_resuming_job(connection, job_id, claim=owner)
    assert resumed is not None
    if advance_checkpoint:
        output = graph.invoke(Command(resume=resumed.response), config)
        assert output["__interrupt__"][0].value["kind"] == "confirm_taste"
    return resumed.job


class SchoolMealTools:
    def fetch_neis_meals(self, source_id, start, end):
        return {
            "status": "ok",
            "rows": [
                {
                    "source_id": source_id,
                    "date": start,
                    "meal": "lunch",
                    "items": [{"menu": "밥", "allergy_numbers": None}],
                }
            ],
        }

    save_school_meals = staticmethod(save_school_meals)


def verify_school_meal_recovery(connection, saver):
    source_id = "neis:office:smoke"
    meal_date = "2026-12-03"
    job_id = create_queued_job(
        connection, household_id=household, created_by=actor, graph="school_meal"
    )
    running = take_queued_job(connection, job_id, claim=owner)
    graph = build_graph("school_meal", SchoolMealTools(), checkpointer=saver)
    config = {"configurable": {"thread_id": job_id}}
    pending = graph.invoke(
        {
            "job_id": job_id,
            "source_id": source_id,
            "source_type": "neis",
            "start": meal_date,
            "end": meal_date,
        },
        config,
    )["__interrupt__"][0].value
    kind = pending["kind"]
    assert kind == "confirm_schedule_cells"
    assert save_job_outcome(
        connection,
        running,
        status="waiting",
        pending_type=kind,
        pending_payload={key: value for key, value in pending.items() if key != "kind"},
    )
    assert accept_job_response(
        connection,
        job_id=job_id,
        household_id=household,
        pending_type=kind,
        expected_version=running.version + 1,
        response_data={
            "period": pending["period"],
            "ranges": [],
            "cells": [
                {
                    "cell_id": pending["cells"][0]["cell_id"],
                    "date": meal_date,
                    "meal": "lunch",
                    "menus": [{"name": "밥", "allergy_numbers": None}],
                }
            ],
        },
        actor_id=actor,
        actor_role="parent",
        request_time=now,
    )
    old = take_resuming_job(connection, job_id, claim=owner)
    point = recover_claim(connection, read_claim(connection, job_id), checkpointer=saver)
    assert point["reason"] == "pending_matches" and point["updated"]
    assert not save_job_outcome(connection, old.job, status="failed", error_code="STALE")
    recovered = take_resuming_job(connection, job_id, claim=owner)
    output = graph.invoke(Command(resume=recovered.response), config)
    assert output["result"]["saved_count"] == 1
    assert save_school_meals(source_id, output["rows"], job_id) == 1
    with closing(connection.cursor()) as cursor:
        cursor.execute("SELECT COUNT(*) FROM school_meal WHERE confirming_job_id = %s", (job_id,))
        assert cursor.fetchone() == (1,)
        cursor.execute("SELECT COUNT(*) FROM school_meal_save WHERE job_id = %s", (job_id,))
        assert cursor.fetchone() == (1,)
        cursor.execute("DELETE FROM school_meal WHERE confirming_job_id = %s", (job_id,))
        cursor.execute("DELETE FROM school_meal_save WHERE job_id = %s", (job_id,))
    print("MySQL running recovery: recovered graph C writes one meal and one receipt.")


with open_mysql() as connection, open_mysql_checkpointer() as saver:
    fresh = make_running(connection, saver, graph_name="dinner_plan")
    claim = read_claim(connection, fresh.job_id)
    assert claim.hostname == owner.hostname and claim.task_id == owner.task_id
    assert claim.claimed_at is not None
    assert recover_claim(connection, claim, checkpointer=saver) == {
        "action": "queued",
        "reason": "not_started",
        "target": "queued",
        "updated": True,
    }
    assert not save_job_outcome(connection, fresh, status="failed", error_code="STALE")
    assert not recover_claim(connection, claim, checkpointer=saver)["updated"]

    matching = make_running(connection, saver, graph_name="meal_record")
    claim = read_claim(connection, matching.job_id)
    assert claim.hostname == owner.hostname and claim.task_id == owner.task_id
    assert recover_claim(connection, claim, checkpointer=saver) == {
        "action": "resuming",
        "reason": "pending_matches",
        "target": "resuming",
        "updated": True,
    }
    restored = read_claim(connection, matching.job_id)
    assert restored.job.accepted_input == claim.job.accepted_input
    assert restored.job.accepted_version == claim.job.accepted_version
    assert restored.job.pending_type == claim.job.pending_type
    assert restored.job.pending_payload == claim.job.pending_payload
    assert restored.job.version == claim.job.version + 1
    assert not save_job_outcome(connection, matching, status="failed", error_code="STALE")

    advanced = make_running(connection, saver, graph_name="meal_record", advance_checkpoint=True)
    claim = read_claim(connection, advanced.job_id)
    assert recover_claim(connection, claim, checkpointer=saver) == {
        "action": "manual",
        "reason": "checkpoint_advanced",
        "updated": False,
    }
    assert read_claim(connection, advanced.job_id) == claim
    assert recover_claim(connection, claim, checkpointer=saver, fail=True)["updated"]
    with closing(connection.cursor()) as cursor:
        cursor.execute("SELECT status, error_code FROM agent_job WHERE id = %s", (advanced.job_id,))
        assert cursor.fetchone() == ("failed", "WORKER_LOST")
    verify_school_meal_recovery(connection, saver)
    with closing(connection.cursor()) as cursor:
        cursor.execute("DELETE FROM agent_job WHERE household_id = %s", (household,))

print("MySQL running recovery: claim, pending_matches, checkpoint_advanced, stale write verified.")
