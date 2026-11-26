"""Graph A, A1-A4: context lookup, ranked candidates and the parent's menu choice."""

from datetime import date

import pytest
from conftest import all_labels, base_conditions
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.menu_choice import build_menu_choice_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer, JobForbidden
from app.r3.menu_tools import R3MenuTools
from app.r3.school_meal import build_school_meal

HOUSEHOLD = "house-1"
MEAL_DATE = "2026-12-01"

CANDIDATE = {
    "candidate_id": "C001",
    "menu_id": "C001",
    "version": 3,
    "name": "두부 채소 카레",
    "is_new": False,
    "main_food_group": "grain",
    "child_tip": "카레 가루 넣기 전 아이 몫을 덜어 주세요.",
    "photo_targets": [{"ingredient_id": "tofu", "name": "두부"}],
    "manual_ingredients": [{"ingredient_id": "soy_sauce", "name": "간장"}],
    "needs_confirmation": [],
}


class FakeTools:
    """Stand-ins for R6 lookups and R3 ranking. No rules are computed here."""

    def __init__(self, candidates=None, rejected=None, source_id="school-1"):
        self.candidates = [CANDIDATE] if candidates is None else candidates
        self.rejected = rejected or []
        self.source_id = source_id
        self.calls: list[tuple[str, dict]] = []

    def load_menu_context(self, household_id, meal_date):
        self.calls.append(("load_menu_context", {"meal_date": meal_date}))
        return {
            "conditions": base_conditions(allergies=["우유"]),
            "favorite_menu_ids": ["C001"],
            "recent_menu_ids": [],
            "food_group_counts": {"grain": 2},
            "school_source_id": self.source_id,
            "school_schedules": [],
        }

    def build_school_meal(self, schedules, *, source_id, meal_date, allergies):
        self.calls.append(("build_school_meal", {"meal_date": meal_date, "allergies": allergies}))
        return {"status": "none", "items": [], "source_id": source_id}

    def rank_menus(self, conditions, **kw):
        self.calls.append(("rank_menus", {"conditions": conditions, **kw}))
        return {"candidates": self.candidates, "rejected": self.rejected}


def start(tools):
    graph = build_menu_choice_graph(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    return runner, runner.start("job-1", HOUSEHOLD, {"meal_date": MEAL_DATE})


def answer(runner, job, value, role="parent"):
    return runner.resume(job.job_id, HOUSEHOLD, role, job.version, value)


def test_waits_for_menu_choice_with_screen_fields_only():
    runner, job = start(FakeTools())

    assert job.status == "waiting"
    assert job.pending == {
        "kind": "choose_menu",
        "options": [
            {
                "candidate_id": "C001",
                "name": "두부 채소 카레",
                "is_new": False,
                "child_tip": "카레 가루 넣기 전 아이 몫을 덜어 주세요.",
                "main_food_group": "grain",
            }
        ],
        "cannot_cook_option": True,
    }


def test_lookup_feeds_school_meal_and_history_into_ranking():
    tools = FakeTools()
    start(tools)

    meal = dict(tools.calls)["build_school_meal"]
    assert meal == {"meal_date": date(2026, 12, 1), "allergies": ["우유"]}
    ranked = dict(tools.calls)["rank_menus"]
    assert ranked["conditions"]["school_meal"]["status"] == "none"
    assert ranked["favorite_menu_ids"] == ["C001"]
    assert ranked["food_group_counts"] == {"grain": 2}
    assert ranked["tried_menu_ids"] == []


def test_no_registered_school_continues_without_lunch_info():
    tools = FakeTools(source_id=None)
    runner, job = start(tools)

    assert "build_school_meal" not in dict(tools.calls)
    assert dict(tools.calls)["rank_menus"]["conditions"]["school_meal"]["status"] == "none"
    assert job.pending["kind"] == "choose_menu"


def test_chosen_menu_hands_off_ranked_data_not_client_data():
    runner, job = start(FakeTools())

    job = answer(runner, job, {"candidate_id": "C001"})

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["selected_menu"] == {
        "menu_id": "C001",
        "version": 3,
        "photo_targets": [{"ingredient_id": "tofu", "name": "두부"}],
        "manual_ingredients": [{"ingredient_id": "soy_sauce", "name": "간장"}],
    }


def test_cannot_cook_skips_photos():
    runner, job = start(FakeTools())

    job = answer(runner, job, {"cannot_cook": True})

    assert (job.status, job.result_status) == ("done", "substitute")


def test_no_candidate_holds_without_waiting():
    rejected = [{"menu_id": "C001", "issues": [{"code": "allergen_hit"}]}]
    runner, job = start(FakeTools(candidates=[], rejected=rejected))

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "no_candidate"
    assert job.result["details"] == {"rejected_codes": ["allergen_hit"]}


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"candidate_id": "C999"},
        {"candidate_id": ""},
        {"candidate_id": "C001", "cannot_cook": True},
        {"cannot_cook": False},
        {"candidate_id": "C001", "confirmed_by": {"role": "parent"}},
        "C001",
    ],
)
def test_invalid_choice_is_rejected_and_can_be_resent(bad):
    runner, job = start(FakeTools())

    with pytest.raises(InvalidAnswer):
        answer(runner, job, bad)

    # Rejected before the claim, so the same version still accepts a valid answer.
    assert answer(runner, job, {"candidate_id": "C001"}).result_status == "approved"


def test_member_cannot_choose_menu():
    runner, job = start(FakeTools())

    with pytest.raises(JobForbidden):
        answer(runner, job, {"candidate_id": "C001"}, role="member")


def test_requires_checkpointer():
    with pytest.raises(ValueError, match="checkpointer"):
        build_menu_choice_graph(FakeTools(), checkpointer=None)


class R3Tools(R3MenuTools):
    """Real R3 ranking and lunch Tools; only the R6 lookup is stubbed."""

    def __init__(self, catalog, conditions):
        super().__init__(catalog)
        self._conditions_in = conditions

    def load_menu_context(self, household_id, meal_date):
        return {
            "conditions": self._conditions_in,
            "favorite_menu_ids": [],
            "recent_menu_ids": [],
            "food_group_counts": {},
            "school_source_id": "school-1",
            "school_schedules": [],
        }

    def build_school_meal(self, schedules, **kw):
        return build_school_meal(schedules, **kw)


def test_real_r3_tools_offer_verified_menu(verified_catalog):
    tools = R3Tools(verified_catalog, base_conditions(product_labels=all_labels(verified_catalog)))
    runner, job = start(tools)

    assert job.pending["kind"] == "choose_menu"
    offered = [option["candidate_id"] for option in job.pending["options"]]
    assert offered
    job = answer(runner, job, {"candidate_id": offered[0]})
    assert job.result["selected_menu"]["menu_id"] == offered[0]
    assert len(job.result["selected_menu"]["photo_targets"]) <= 6
