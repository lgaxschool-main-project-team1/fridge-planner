import pytest
from graph_a_fakes import EGG, HOUSEHOLD, TOFU, Tools, menu, plan_ok, plan_with, reply
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_a import build_graph_a
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer, JobForbidden


class SideTools(Tools):
    def __init__(self):
        super().__init__(menu([], [TOFU]))
        self.reject_side = False
        self.recommended = 0

    def can_offer_sides(self):
        return True

    def side_menu_choices(self, conditions, main_id, *, favorite_menu_ids):
        assert main_id == "C001"
        self.recommended += 1
        return [
            {
                "menu_id": menu_id,
                "name": name,
                "version": 4,
                "place": place,
                "ingredients": [{**item, "pantry": True} for item in ingredients],
            }
            for menu_id, name, place, ingredients in (
                ("S01", "두부국", "soup", [TOFU, EGG]),
                ("S02", "맑은국", "soup", [TOFU]),
                ("S03", "채소 반찬", "vegetable", [TOFU]),
            )
        ]

    def recheck_plan(self, menu_id, version, conditions, presence, **kwargs):
        if menu_id == "C001":
            return {**plan_ok(), "food_groups": ["단백질"]}
        assert version == 4
        assert "challenge" not in conditions
        if self.reject_side:
            return plan_with(issues=[{"code": "allergen_hit", "message": "알레르기 충돌"}])
        result = plan_ok()
        result["food_groups"] = ["채소", "단백질"]
        result["child_tip"] = "아이 몫을 덜어 주세요."
        return result


def _start(tools, *, include_sides=True):
    runner = GraphRunner(build_graph_a(tools, InMemorySaver()), "dinner_plan", InMemoryJobLedger())
    initial = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    assert initial.pending["side_selection"] is True
    answer = {"candidate_id": "C001"}
    if include_sides:
        answer["include_sides"] = True
    return runner, reply(runner, initial, answer)


def _check_ingredients(runner, job):
    assert job.pending["kind"] == "confirm_ingredients"
    ids = [item["ingredient_id"] for item in job.pending["items"]]
    assert ids == ["tofu", "egg"]
    return reply(runner, job, {"items": [{"ingredient_id": id_, "present": True} for id_ in ids]})


def test_basket_is_explicit_parent_only_and_approves_one_combined_plan():
    tools = SideTools()
    runner, job = _start(tools)
    assert job.pending["kind"] == "choose_sides"
    assert "ingredients" not in job.pending["options"][0]
    for ids in (["outside"], ["S01", "S01"], ["S01", "S02"]):
        with pytest.raises(InvalidAnswer):
            reply(runner, job, {"menu_ids": ids})
    with pytest.raises(JobForbidden):
        runner.resume(job.job_id, HOUSEHOLD, "member", job.version, {"menu_ids": ["S01"]})
    job = reply(runner, job, {"menu_ids": ["S01", "S03"]})
    job = _check_ingredients(runner, job)
    assert job.pending["kind"] == "approve_plan"
    assert job.pending["ingredients"][0]["need_min"] == 450
    assert [side["menu_id"] for side in job.pending["side_dishes"]] == ["S01", "S03"]
    assert tools.recommended == 1
    job = reply(runner, job, {"approved": True})
    assert job.result["status"] == "approved"
    assert job.result["menu"]["menu_id"] == "C001"
    assert job.result["ingredients"][0]["need_max"] == 600
    assert job.result["food_groups"] == ["단백질", "채소"]
    assert job.result["side_dishes"][0]["child_tip"] == "아이 몫을 덜어 주세요."


def test_latest_side_allergy_blocks_the_approval():
    tools = SideTools()
    runner, job = _start(tools)
    job = reply(runner, job, {"menu_ids": ["S01"]})
    job = _check_ingredients(runner, job)
    tools.reject_side = True
    job = reply(runner, job, {"approved": True})
    assert job.result["status"] == "held"
    assert job.result["reason"] == "validation_failed"
    assert job.result["details"]["issues"][0]["code"] == "allergen_hit"


def test_existing_client_and_parent_who_skips_can_cook_main_only():
    tools = SideTools()
    _, job = _start(tools, include_sides=False)
    assert job.pending["kind"] == "confirm_ingredients"
    assert tools.recommended == 0
    runner, job = _start(tools)
    job = reply(runner, job, {"menu_ids": []})
    assert [row["ingredient_id"] for row in job.pending["items"]] == ["tofu"]


def test_parent_can_drop_sides_before_approval_when_ingredient_is_missing():
    runner, job = _start(SideTools())
    job = reply(runner, job, {"menu_ids": ["S01"]})
    job = reply(
        runner,
        job,
        {
            "items": [
                {"ingredient_id": "tofu", "present": True},
                {"ingredient_id": "egg", "present": False},
            ]
        },
    )
    assert {row["id"] for row in job.pending["options"]} == {"shop", "main_only"}
    job = reply(runner, job, {"option_id": "main_only"})
    assert job.pending["kind"] == "approve_plan"
    assert "side_dishes" not in job.pending
    assert job.pending["ingredients"][0]["need_min"] == 150
