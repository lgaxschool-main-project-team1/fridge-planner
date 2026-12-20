from contextlib import nullcontext
from unittest.mock import MagicMock, Mock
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
    assert "school_source_id" not in context.call_args.kwargs
    assert "favorite_menu_ids" not in context.call_args.kwargs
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


def test_unconfigured_school_photo_tool_does_not_recognize():
    tools = tools_factory.tools_for_job(claimed_job("school_meal"))
    assert tools.check_schedule_quality("photo")["ok"] is False
    with pytest.raises(ValueError, match="Vision"):
        tools.recognize_schedule("photo")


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


def test_dinner_context_passes_saved_challenge_and_job_skip(monkeypatch):
    job = ClaimedJob(str(uuid4()), str(uuid4()), "dinner_plan", 2, {"skip_challenge_today": True})
    saved = {"vegetable": "브로콜리", "start_date": DAY, "previous_vegetables": []}
    context = Mock(return_value={"household_challenge": saved})
    monkeypatch.setattr(tools_factory, "build_menu_context", context)

    result = tools_factory.tools_for_job(job).load_menu_context(job.household_id, DAY)

    assert context.call_args.kwargs["include_challenge"] is True
    assert result == {
        "household_challenge": saved,
        "preferences": {"skip_challenge_today": True},
    }


def test_ranking_stock_is_off_by_default_and_uses_only_recent_rows(monkeypatch):
    from contextlib import nullcontext
    from datetime import UTC, datetime, timedelta

    from app.db.households.stock import StockEntry

    job = claimed_job("dinner_plan")
    tools = tools_factory.DinnerPlanTools(job, tools_factory._dinner_catalog())
    now = datetime.now(UTC)
    read = Mock(
        return_value=[
            StockEntry("tofu", True, now - timedelta(hours=1), 1),
            StockEntry("egg", False, now - timedelta(hours=2), 1),
            StockEntry("onion", True, now - timedelta(hours=30), 1),
            # A future unconfirmed source (#329 "vision") never reaches ranking.
            StockEntry("carrot", True, now - timedelta(hours=1), 1, origin="vision"),
        ]
    )
    monkeypatch.setattr(tools_factory, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(tools_factory, "read_stock", read)

    monkeypatch.delenv("ONEEAT_STOCK_RANKING", raising=False)
    assert tools.load_ranking_stock() is None
    read.assert_not_called()

    monkeypatch.setenv("ONEEAT_STOCK_RANKING", "on")
    assert tools.load_ranking_stock() == [
        {"ingredient_id": "tofu", "present": True},
        {"ingredient_id": "egg", "present": False},
    ]
    read.side_effect = OSError("down")
    assert tools.load_ranking_stock() is None


def test_stock_video_jobs_get_the_video_tools():
    job = ClaimedJob(str(uuid4()), str(uuid4()), "stock_video", 1, {"video_ids": [str(uuid4())]})
    assert isinstance(tools_factory.tools_for_job(job), tools_factory.StockVideoTools)
    with pytest.raises(ValueError):
        tools_factory.StockVideoTools(ClaimedJob(str(uuid4()), str(uuid4()), "stock_video", 1, {}))


@pytest.mark.parametrize("failing", ["read", "inventory"])
def test_stock_video_adapter_deletes_every_original_after_an_unexpected_error(monkeypatch, failing):
    """#430 review: one failed video must not leave the other originals behind."""
    import io

    from app.tools import stock_video

    s3 = Mock()
    s3.get_object.side_effect = lambda **_: {"Body": io.BytesIO(b"video")}
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "private-bucket")
    monkeypatch.setattr(stock_video, "photo_s3_client", lambda: s3)
    video_ids = [str(uuid4()) for _ in range(3)]
    household_id = str(uuid4())
    job = ClaimedJob(str(uuid4()), household_id, "stock_video", 1, {"video_ids": video_ids})
    tools = tools_factory.StockVideoTools(job)
    analyze = Mock(side_effect=[{"status": "ok", "events": []}, OSError("disk full")])
    monkeypatch.setattr(stock_video.agent, "analyze_video", analyze)
    inventory = Mock(return_value=stock_video.agent.Inventory())
    if failing == "inventory":
        inventory.side_effect = OSError("disk full")
    monkeypatch.setattr(tools.reader, "inventory", inventory)

    with pytest.raises(OSError, match="disk full"):
        tools.read_videos(video_ids)

    deleted = {call.kwargs["Key"] for call in s3.delete_object.call_args_list}
    assert deleted == {stock_video.video_object_key(household_id, v) for v in video_ids}
    # The failure ends the job; the remaining videos are deleted, not sent out.
    assert analyze.call_count == (2 if failing == "read" else 0)


def test_stock_scan_adapter_maps_vision_names_with_stock_api_names(monkeypatch):
    job = ClaimedJob(str(uuid4()), str(uuid4()), "stock_scan", 1, {"image_id": str(uuid4())})
    tools = tools_factory.tools_for_job(job)
    assert isinstance(tools, tools_factory.StockScanTools)
    monkeypatch.setattr(tools_factory, "_stock_names", lambda: {"onion": "양파"})
    monkeypatch.setattr(tools_factory, "_extra_stock_names", lambda: {"fs_garlic": "마늘"})
    items = [{"name": "양파", "status": "confirmed"}, {"name": "마늘", "status": "confirmed"}]
    assert tools.map_scanned_items(items)["recognized"] == [
        {"ingredient_id": "onion", "name": "양파", "seen_as": "양파", "status": "confirmed"},
        {"ingredient_id": "fs_garlic", "name": "마늘", "seen_as": "마늘", "status": "confirmed"},
    ]
    with pytest.raises(ValueError):
        tools_factory.StockScanTools(ClaimedJob(str(uuid4()), str(uuid4()), "stock_scan", 1, {}))


def test_label_context_reads_parent_declarations_for_this_job(monkeypatch):
    """#400: the worker asks the declaration store for this job, not an empty context."""
    from contextlib import nullcontext

    job = claimed_job("dinner_plan")
    tools = tools_factory.DinnerPlanTools(job, tools_factory._dinner_catalog())
    read = Mock(
        return_value={
            "current_product_ids": {"oil": "family:x"},
            "product_facts": {},
            "label_proofs": {},
        }
    )
    monkeypatch.setattr(tools_factory, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(tools_factory, "read_label_context", read)

    assert tools.load_label_context(job.household_id, ["oil"], profile_version=2)[
        "current_product_ids"
    ] == {"oil": "family:x"}
    assert read.call_args.kwargs["profile_version"] == 2
    assert read.call_args.kwargs["job_id"] == job.job_id
    assert read.call_args.kwargs["household_id"] == job.household_id

    read.side_effect = OSError("down")
    assert tools.load_label_context(job.household_id, ["oil"], profile_version=2) == {
        "current_product_ids": {},
        "product_facts": {},
        "label_proofs": {},
    }
    with pytest.raises(ValueError):
        tools.load_label_context("another-household", ["oil"], profile_version=2)


# #452: graph B reads the challenge that began after the plan was approved.
def _meal_tools(monkeypatch, current, source='{"meal_date": "2026-12-17"}'):
    connection = MagicMock()
    connection.cursor.return_value.fetchone.return_value = None if source is None else (source,)
    read = Mock(return_value=current)
    monkeypatch.setattr(tools_factory, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(tools_factory, "read_challenge", read)
    job = ClaimedJob(str(uuid4()), str(uuid4()), "meal_record", 2, {"plan": {"plan_id": "p-1"}})
    tools = tools_factory.MealRecordTools(job)
    return tools, read, job.household_id, connection.cursor.return_value


def _challenge(vegetable, start):
    return {"vegetable": vegetable, "start_date": start, "previous_vegetables": [], "version": 1}


def test_meal_tools_return_the_challenge_running_on_the_dinner_date(monkeypatch):
    tools, read, household_id, cursor = _meal_tools(
        monkeypatch, _challenge("브로콜리", "2026-12-17")
    )

    assert tools.load_current_challenge("2026-12-17") == {
        "vegetable": "브로콜리",
        "ingredient_id": "broccoli",
    }
    assert read.call_args.args[1] == household_id  # scoped to the claimed household
    assert cursor.execute.call_args.args[1] == ("p-1", household_id)


@pytest.mark.parametrize(
    "current",
    [
        None,
        _challenge("브로콜리", "2026-12-18"),  # started after the dinner (late correction)
        _challenge("없는 채소", "2026-12-01"),
    ],
)
def test_meal_tools_return_no_challenge_for_another_date_or_unknown_vegetable(monkeypatch, current):
    tools, _, _, _ = _meal_tools(monkeypatch, current)

    assert tools.load_current_challenge("2026-12-17") is None


@pytest.mark.parametrize(
    "source",
    [
        '{"meal_date": "2026-12-17", "skip_challenge_today": true}',  # parent skipped today
        None,  # plan not found in this household
    ],
)
def test_meal_tools_keep_a_skipped_or_unknown_plan_without_a_challenge(monkeypatch, source):
    tools, _, _, _ = _meal_tools(monkeypatch, _challenge("브로콜리", "2026-12-01"), source)

    assert tools.load_current_challenge("2026-12-17") is None


def test_registered_egg_answers_a_recipe_that_says_the_other_name(monkeypatch):
    """The fridge says 달걀, the recipe 계란: do not ask again, but the own row wins."""
    from contextlib import nullcontext
    from datetime import UTC, datetime, timedelta

    from app.db.households.stock import StockEntry

    tools = tools_factory.DinnerPlanTools(
        claimed_job("dinner_plan"), tools_factory._dinner_catalog()
    )
    now = datetime.now(UTC)
    egg = StockEntry("egg", True, now - timedelta(hours=1), 1)
    rows = [egg]
    monkeypatch.setattr(tools_factory, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(tools_factory, "read_stock", lambda *_: rows)

    items = tools.load_household_stock(["fs_01622928ec", "tofu"])["items"]
    assert items.keys() == {"fs_01622928ec"}
    assert items["fs_01622928ec"]["present"] is True

    rows.append(StockEntry("fs_01622928ec", False, now - timedelta(hours=2), 1))
    items = tools.load_household_stock(["fs_01622928ec"])["items"]
    assert items["fs_01622928ec"]["present"] is False
