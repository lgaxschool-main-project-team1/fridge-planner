import pytest
from graph_a_fakes import (
    EGG,
    HOUSEHOLD,
    TOFU,
    WITH_EGG_MENU_AND_SHOP,
    Tools,
    menu,
    plan_ok,
    plan_with,
    reply,
)
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_a import build_graph_a
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer, JobForbidden


class SideTools(Tools):
    def __init__(self, *, agents=None, alternatives=None):
        super().__init__(menu([], [TOFU]), alternatives=alternatives)
        self.alternative_agents = agents
        self.reject_side = False
        self.side_unavailable = False
        self.recommended = 0
        self.rechecked = []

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
        self.rechecked.append(menu_id)
        if menu_id == "C001":
            return {**plan_ok(), "food_groups": ["단백질"]}
        assert version == 4
        assert "challenge" not in conditions
        if self.reject_side:
            return plan_with(issues=[{"code": "allergen_hit", "message": "알레르기 충돌"}])
        if self.side_unavailable:
            return plan_with(issues=[{"code": "menu_unavailable"}])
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


class SideBasketAgents:
    def __init__(self):
        self.options = []
        self.route_calls = 0

    def supervisor_route(self, context, routes, *, deadline):
        self.route_calls += 1
        return {"route": "plan_only", "note": ""}

    def supervisor_integrate(self, context, options, opinions, *, deadline):
        self.options.append(options)
        return {"recommended": "shop", "alternative": "menu_1", "note": ""}


@pytest.mark.parametrize("choice", ["main_only", "shop"])
def test_a7_coordinates_visible_options_and_keeps_parent_side_choices(choice):
    agents = SideBasketAgents()
    tools = SideTools(agents=agents, alternatives=[WITH_EGG_MENU_AND_SHOP])
    runner, job = _start(tools)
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

    assert job.pending["kind"] == "choose_alternative"
    assert [row["id"] for row in job.pending["options"]] == ["menu:C002", "shop", "main_only"]
    (shopping,) = (option for option in agents.options[0] if option["type"] == "shopping")
    assert [item["name"] for item in shopping["items"]] == ["달걀"]
    assert len(tools.a7_calls) == agents.route_calls == 1

    job = reply(runner, job, {"option_id": choice})
    assert job.pending["kind"] == "approve_plan"
    assert len(agents.options) == 1
    if choice == "shop":
        assert [side["menu_id"] for side in job.pending["side_dishes"]] == ["S01"]
        expected_rechecks = ["C001", "S01"]
    else:
        assert "side_dishes" not in job.pending
        expected_rechecks = ["C001"]
    assert tools.rechecked == expected_rechecks
    job = reply(runner, job, {"approved": True})
    assert job.result["status"] == "approved"
    assert tools.rechecked == expected_rechecks * 2
    assert len(tools.a7_calls) == len(agents.options) == 1
    values = runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values
    assert any(
        row["point"] == "A7" and row["agent"] == "parent" and row["choice"] == choice
        for row in values["agent_messages"]
    )


def test_a7_leaves_parent_only_options_alone_when_there_is_nothing_to_rank():
    agents = SideBasketAgents()
    tools = SideTools(agents=agents)
    runner, job = _start(tools)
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
    assert [row["id"] for row in job.pending["options"]] == ["shop", "main_only"]
    assert agents.options == []
    assert agents.route_calls == 0


def test_a8_recheck_does_not_offer_shopping_for_a_side_that_is_unavailable():
    agents = SideBasketAgents()
    tools = SideTools(agents=agents, alternatives=[WITH_EGG_MENU_AND_SHOP])
    tools.side_unavailable = True
    runner, job = _start(tools)

    job = reply(runner, job, {"menu_ids": ["S01"]})
    job = _check_ingredients(runner, job)

    assert job.pending["kind"] == "choose_alternative"
    assert [row["id"] for row in job.pending["options"]] == ["menu:C002", "main_only"]
    assert agents.options == []
    assert agents.route_calls == 0
