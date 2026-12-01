from unittest.mock import Mock
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger
from app.jobs.worker_claim import ClaimedJob
from app.tools.errors import VisionUnavailable
from app.worker import tools_factory

SOURCE = "neis:B10:1234567"
DAY = "2026-12-01"


def claimed_job(graph):
    return ClaimedJob(str(uuid4()), str(uuid4()), graph, 2, {})


def test_factory_selects_only_the_claimed_graph():
    job = claimed_job("dinner_plan")
    dinner = Mock()
    school = Mock()
    factory = tools_factory.create_tools_factory(dinner_plan=dinner, school_meal=school)

    assert factory(job) is dinner.return_value
    dinner.assert_called_once_with(job)
    school.assert_not_called()
    with pytest.raises(ValueError, match="No tool adapter"):
        factory(claimed_job("monthly_report"))


def test_dinner_context_is_scoped_and_does_not_invent_photo_results(monkeypatch):
    job = claimed_job("dinner_plan")
    context = Mock(return_value={"conditions": {"allergy_status": "unknown", "allergies": []}})
    monkeypatch.setattr(tools_factory, "build_menu_context", context)
    tools = tools_factory.tools_for_job(job)

    assert tools.load_menu_context(job.household_id, DAY) == context.return_value
    assert context.call_args.args == (job.household_id, DAY)
    assert context.call_args.kwargs["school_source_id"] is None
    with pytest.raises(ValueError, match="household"):
        tools.load_menu_context(str(uuid4()), DAY)
    assert tools.check_photo_quality("photo")["ok"] is False
    with pytest.raises(VisionUnavailable):
        tools.recognize_ingredients("photo", [])
    assert tools.load_substitute_candidates(job.household_id, DAY)["candidates"] == []


def test_school_meal_adapter_can_run_parent_confirmation_and_pass_through_zero(monkeypatch):
    job = claimed_job("school_meal")
    fetch = Mock(
        return_value={
            "status": "ok",
            "rows": [
                {
                    "source_id": SOURCE,
                    "date": DAY,
                    "meal": "lunch",
                    "items": [{"menu": "현미밥", "allergy_numbers": None, "raw": "현미밥"}],
                }
            ],
        }
    )
    store = Mock(return_value=0)
    monkeypatch.setattr(tools_factory, "fetch_neis_meals_with_fallback", fetch)
    monkeypatch.setattr(tools_factory, "save_school_meals", store)
    tools = tools_factory.tools_for_job(job)
    runner = GraphRunner(
        build_graph(job.graph, tools, checkpointer=InMemorySaver()),
        "school_meal",
        InMemoryJobLedger(),
    )
    pending = runner.start(
        job.job_id,
        job.household_id,
        {"source_type": "neis", "source_id": SOURCE, "start": DAY, "end": DAY},
    )
    fetch.assert_called_once_with(SOURCE, DAY, DAY, household_id=job.household_id)
    assert pending.pending["kind"] == "confirm_schedule_cells"
    store.assert_not_called()

    cell = pending.pending["cells"][0]
    result = runner.resume(
        job.job_id,
        job.household_id,
        "parent",
        pending.version,
        {
            "period": pending.pending["period"],
            "cells": [
                {
                    "cell_id": cell["cell_id"],
                    "date": DAY,
                    "meal": "lunch",
                    "menus": [{"name": "현미밥", "allergy_numbers": None}],
                }
            ],
            "ranges": [],
        },
        actor_id="parent-1",
    )

    assert (result.status, result.result_status) == ("done", "approved")
    assert result.result["saved_count"] == 0
    assert store.call_args.args[0] == SOURCE
    assert store.call_args.args[1][0]["confirmed"] is True
    assert store.call_args.args[2] == job.job_id
    with pytest.raises(ValueError, match="job ID"):
        tools.save_school_meals(SOURCE, [], str(uuid4()))


def test_school_photo_path_does_not_claim_cleanup_success():
    tools = tools_factory.tools_for_job(claimed_job("school_meal"))
    assert tools.check_schedule_quality("photo")["ok"] is False
    with pytest.raises(ValueError, match="Vision"):
        tools.recognize_schedule("photo")
    assert tools.delete_schedule_image("photo") == {"deleted": False}


def test_dinner_adapter_holds_when_no_reviewed_menu_is_available(monkeypatch):
    job = claimed_job("dinner_plan")
    monkeypatch.setattr(
        tools_factory, "_dinner_catalog", lambda: tools_factory.Catalog(combos=(), ingredients={})
    )
    monkeypatch.setattr(
        tools_factory,
        "build_menu_context",
        lambda *args, **kwargs: {
            "conditions": {"allergy_status": "unknown", "allergies": []},
            "school_source_id": None,
            "food_group_counts": {},
        },
    )
    runner = GraphRunner(
        build_graph(job.graph, tools_factory.tools_for_job(job), checkpointer=InMemorySaver()),
        "dinner_plan",
        InMemoryJobLedger(),
    )

    result = runner.start(job.job_id, job.household_id, {"meal_date": DAY})

    assert (result.status, result.result_status) == ("done", "held")
    assert result.result["reason"] == "no_candidate"


def test_dinner_adapter_offers_reviewed_menu_without_appliance_data(monkeypatch, verified_catalog):
    job = claimed_job("dinner_plan")
    monkeypatch.setattr(tools_factory, "_dinner_catalog", lambda: verified_catalog)

    def menu_context(household_id, meal_date, *, conditions, **kwargs):
        assert (household_id, meal_date) == (job.household_id, DAY)
        return {
            "conditions": {**conditions, "allergy_status": "known", "allergies": []},
            "school_source_id": None,
            "food_group_counts": {},
        }

    monkeypatch.setattr(tools_factory, "build_menu_context", menu_context)
    runner = GraphRunner(
        build_graph(job.graph, tools_factory.tools_for_job(job), checkpointer=InMemorySaver()),
        "dinner_plan",
        InMemoryJobLedger(),
    )

    result = runner.start(job.job_id, job.household_id, {"meal_date": DAY})

    assert result.pending["kind"] == "choose_menu"
    assert result.pending["options"][0]["candidate_id"] == "C001"


def test_dinner_catalog_is_selected_only_by_explicit_demo_path(monkeypatch, tmp_path):
    load = Mock()
    monkeypatch.setattr(tools_factory, "load_catalog", load)
    monkeypatch.delenv("ONEEAT_DEMO_CATALOG_DIR", raising=False)
    tools_factory._dinner_catalog.cache_clear()
    try:
        assert tools_factory._dinner_catalog() is load.return_value
        load.assert_called_once_with()

        load.reset_mock()
        monkeypatch.setenv("ONEEAT_DEMO_CATALOG_DIR", str(tmp_path))
        tools_factory._dinner_catalog.cache_clear()
        assert tools_factory._dinner_catalog() is load.return_value
        load.assert_called_once_with(tmp_path / "combos.json", tmp_path / "ingredients.json")
    finally:
        tools_factory._dinner_catalog.cache_clear()
