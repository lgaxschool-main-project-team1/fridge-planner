"""A7 coordination (#328): supervisor merges planning and shopping opinions.

Unit tests drive ``coordinate`` with scripted agents; graph tests check that the
switch off keeps graph A exactly as before and that the switch on only reorders
the same ``choose_alternative`` options and never calls the agents on resume.
"""

import json
import time

import pytest
from graph_a_fakes import (
    EGG,
    NO_SAFE_MENU,
    TOFU,
    TOFU_TO_BUY,
    WITH_EGG_MENU_AND_SHOP,
    Tools,
    choose,
    menu,
    reply,
    seen,
)
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs import alternative_coordinator as a7
from app.graphs.graph_a import build_graph_a
from app.graphs.runner import InvalidAnswer
from app.tools import alternative_agents_ai


def candidate(menu_id, name, group="grain", is_new=False, asks=0):
    return {
        "candidate_id": menu_id,
        "menu_id": menu_id,
        "version": 1,
        "name": name,
        "is_new": is_new,
        "child_tip": None,
        "main_food_group": group,
        "photo_targets": [EGG],
        "manual_ingredients": [],
        "pending_presence": [{"ingredient_id": "egg"}] * asks,
    }


TWO_MENUS_AND_SHOP = {
    "candidates": [candidate("C002", "달걀 볶음밥"), candidate("C003", "애호박전", "vegetable")],
    "shopping_ingredients": [TOFU_TO_BUY],
    "held_reason": None,
}
NAMES = {"tofu": "두부"}
CONTEXT = {"original_menu": "두부 조림", "missing_ingredients": ["두부"]}


class ScriptedAgents:
    """Returns the scripted answer per method; an Exception instance is raised."""

    def __init__(self, **answers):
        self.answers = {
            "supervisor_route": {"route": "plan_and_shop", "note": "두부는 사기 쉬워요"},
            "plan_pick": {"menu_ref": "menu_1", "note": "확인 질문이 적어요"},
            "shop_opinion": {"opinion": "recommend_buy", "note": "한 가지만 사면 돼요"},
            "supervisor_review": {"decision": "accept", "note": "식품군이 고르게 맞아요"},
            "supervisor_integrate": {
                "recommended": "shop",
                "alternative": "menu_1",
                "note": "원래 메뉴를 살릴 수 있어요",
            },
            **answers,
        }
        self.calls: list[tuple[str, dict]] = []

    def _answer(self, name, **seen_args):
        self.calls.append((name, seen_args))
        answer = self.answers[name]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def supervisor_route(self, context, routes, *, deadline):
        return self._answer("supervisor_route", routes=routes, deadline=deadline)

    def plan_pick(self, context, menus, *, deadline):
        feedback = context.get("supervisor_feedback")
        return self._answer("plan_pick", menus=menus, deadline=deadline, feedback=feedback)

    def shop_opinion(self, context, items, *, deadline):
        return self._answer("shop_opinion", items=items, deadline=deadline)

    def supervisor_review(self, context, picked, others, *, deadline):
        return self._answer("supervisor_review", picked=picked, others=others)

    def supervisor_integrate(self, context, options, opinions, *, deadline):
        return self._answer("supervisor_integrate", options=options, opinions=opinions)

    def names(self):
        return [name for name, _ in self.calls]


def run(agents, alternatives=TWO_MENUS_AND_SHOP, **kw):
    return a7.coordinate(agents, alternatives, CONTEXT, NAMES, **kw)


# --- coordinate ---------------------------------------------------------------


def test_no_agents_keeps_r3_order_without_messages():
    assert run(None) == (None, [])


def test_one_option_skips_every_call():
    agents = ScriptedAgents()
    only_shop = {"candidates": [], "shopping_ingredients": [TOFU_TO_BUY]}

    order, messages = run(agents, only_shop)

    assert order is None
    assert agents.calls == []
    assert [(m["agent"], m["step"], m["source"]) for m in messages] == [("code", "skip", "rule")]


def test_menu_recommendation_is_kept_as_is():
    agents = ScriptedAgents(
        supervisor_integrate={"recommended": "menu_2", "alternative": "shop", "note": ""}
    )

    order, messages = run(agents)

    assert order == ["menu:C003", "shop", "menu:C002"]
    assert "menu_first" not in [m["step"] for m in messages]


def test_shopping_recommendation_is_moved_behind_the_menu():
    agents = ScriptedAgents(
        supervisor_integrate={"recommended": "shop", "alternative": "menu_2", "note": ""}
    )

    order, messages = run(agents)

    assert order == ["menu:C003", "shop", "menu:C002"]
    guard = messages[-1]
    assert (guard["agent"], guard["step"], guard["source"]) == ("code", "menu_first", "code")
    assert guard["choice"] == "애호박전 > 장보기"


def test_full_coordination_moves_recommendation_and_alternative_to_front():
    agents = ScriptedAgents()

    order, messages = run(agents)

    # The supervisor recommended shopping; the code still shows the menu first (PM).
    assert order == ["menu:C002", "shop", "menu:C003"]
    assert sorted(agents.names()) == sorted(
        [
            "supervisor_route",
            "plan_pick",
            "shop_opinion",
            "supervisor_review",
            "supervisor_integrate",
        ]
    )
    steps = [(m["agent"], m["step"], m["source"]) for m in messages]
    assert steps == [
        ("supervisor", "route", "ai"),
        ("planner", "pick", "ai"),
        ("shopping", "opinion", "ai"),
        ("supervisor", "review", "ai"),
        ("supervisor", "integrate", "ai"),
        ("code", "menu_first", "code"),
    ]
    assert messages[-2]["same_as_rule"] is False
    assert messages[-2]["reason"] == "원래 메뉴를 살릴 수 있어요"
    assert dict(agents.calls)["supervisor_integrate"]["opinions"] == [
        {"agent": "planner", "option_ref": "menu_1", "note": "확인 질문이 적어요"},
        {
            "agent": "shopping",
            "option_ref": "shop",
            "opinion": "recommend_buy",
            "note": "한 가지만 사면 돼요",
        },
        {
            "agent": "supervisor_review",
            "option_ref": "menu_1",
            "decision": "accept",
            "note": "식품군이 고르게 맞아요",
        },
    ]


def test_agents_see_names_not_ids():
    agents = ScriptedAgents()

    run(agents)

    sent = dict(agents.calls)
    assert sent["shop_opinion"]["items"] == [
        {"name": "두부", "unit": "g", "need_min": 150, "need_max": 200}
    ]
    assert [m["name"] for m in sent["plan_pick"]["menus"]] == ["달걀 볶음밥", "애호박전"]
    assert "C002" not in repr(agents.calls)


def test_challenge_flag_is_computed_from_r3_ingredients():
    agents = ScriptedAgents()
    alternatives = {
        **TWO_MENUS_AND_SHOP,
        "candidates": [
            candidate("C002", "달걀 볶음밥"),
            {
                **candidate("C003", "애호박전", "vegetable"),
                "manual_ingredients": [{"ingredient_id": "zucchini", "name": "애호박"}],
            },
        ],
    }

    a7.coordinate(agents, alternatives, {**CONTEXT, "challenge_vegetable": "애호박"}, NAMES)

    menus = dict(agents.calls)["plan_pick"]["menus"]
    assert [m["has_challenge_vegetable"] for m in menus] == [False, True]


def test_context_carries_the_original_menu_food_group():
    state = {
        "selected_menu": {"name": "두부 조림", "main_food_group": "protein", "menu_id": "C001"},
        "conditions": {"challenge": {"vegetable": "애호박"}, "servings": {"children": 1}},
    }

    context = a7.coordination_context(state)

    assert context["original_menu"] == "두부 조림"
    assert context["original_menu_food_group"] == "protein"
    assert context["challenge_vegetable"] == "애호박"
    assert "C001" not in repr(context)


def test_context_keeps_today_lunch_out_of_week_counts():
    state = {
        "lunch_food_groups": {"lunch": ["단백질", "채소"]},
        "food_group_counts": {"단백질": 5, "채소": 1, "곡류": 4},
    }

    context = a7.coordination_context(state)

    assert context["today_lunch_food_groups"] == ["단백질", "채소"]
    assert context["week_food_group_counts"] == {"단백질": 4, "곡류": 4}
    assert state["food_group_counts"] == {"단백질": 5, "채소": 1, "곡류": 4}


@pytest.mark.parametrize(
    ("counts", "lunch", "expected_picked", "expected_others"),
    [
        ({"단백질": 3, "곡류": 3}, ["단백질"], (True, True), [(False, 2, False), (True, 1, False)]),
        ({}, [], (None, None), [(None, 2, None), (None, 1, None)]),
        ({"채소": 3}, ["곡류"], (False, False), [(False, 2, True), (False, 1, False)]),
    ],
)
def test_supervisor_receives_computed_group_and_question_comparisons(
    counts, lunch, expected_picked, expected_others
):
    agents = ScriptedAgents()
    alternatives = {
        **TWO_MENUS_AND_SHOP,
        "candidates": [
            candidate("C002", "달걀 볶음밥", "단백질", asks=1),
            candidate("C003", "주먹밥", "곡류", asks=3),
            candidate("C004", "애호박전", "채소", asks=2),
        ],
    }
    context = {**CONTEXT, "week_food_group_counts": counts, "today_lunch_food_groups": lunch}

    order, _ = a7.coordinate(agents, alternatives, context, NAMES)

    assert order == ["menu:C002", "shop", "menu:C003", "menu:C004"]
    calls = dict(agents.calls)
    review = calls["supervisor_review"]
    assert (
        review["picked"]["week_most_eaten"],
        review["picked"]["same_as_lunch"],
    ) == expected_picked
    assert [
        (menu["week_less_than_picked"], menu["questions_more_than_picked"], menu["same_as_lunch"])
        for menu in review["others"]
    ] == expected_others
    assert all("questions_more_than_picked" not in view for view in calls["plan_pick"]["menus"])
    assert all(
        "week_less_than_picked" not in view for view in calls["supervisor_integrate"]["options"]
    )


def test_plan_only_route_skips_the_shopping_agent():
    agents = ScriptedAgents(
        supervisor_route={"route": "plan_only", "note": ""},
        supervisor_integrate={"recommended": "menu_2", "alternative": "menu_1", "note": ""},
    )

    order, _ = run(agents)

    assert "shop_opinion" not in agents.names()
    assert dict(agents.calls)["supervisor_integrate"]["opinions"] == [
        {"agent": "planner", "option_ref": "menu_1", "note": "확인 질문이 적어요"},
        {
            "agent": "supervisor_review",
            "option_ref": "menu_1",
            "decision": "accept",
            "note": "식품군이 고르게 맞아요",
        },
    ]
    assert order == ["menu:C003", "menu:C002", "shop"]


def test_no_shopping_means_plan_only_without_a_route_call():
    agents = ScriptedAgents(
        supervisor_integrate={"recommended": "menu_1", "alternative": "menu_2", "note": ""},
    )
    menus_only = {**TWO_MENUS_AND_SHOP, "shopping_ingredients": []}

    order, messages = run(agents, menus_only)

    assert "supervisor_route" not in agents.names()
    assert messages[0] == {**messages[0], "step": "route", "choice": "plan_only", "source": "rule"}
    assert order == ["menu:C002", "menu:C003"]
    assert messages[-1]["same_as_rule"] is True


def test_repick_happens_once_from_the_remaining_menus():
    agents = ScriptedAgents(
        supervisor_review={"decision": "repick", "note": "이번 주 곡류가 많아요"},
        plan_pick=[
            {"menu_ref": "menu_1", "note": "확인 질문이 적어요"},
            {"menu_ref": "menu_2", "note": "채소를 채워요"},
        ],
        supervisor_integrate={"recommended": "menu_2", "alternative": "shop", "note": ""},
    )

    order, messages = run(agents)

    assert agents.names().count("plan_pick") == 2
    assert agents.names().count("supervisor_review") == 1
    # The second pick saw only the remaining menu; R3 was not asked again.
    second_pick = [args for name, args in agents.calls if name == "plan_pick"][1]
    assert [m["menu_ref"] for m in second_pick["menus"]] == ["menu_2"]
    # The planner hears why the supervisor sent it back; the first pick did not.
    first_pick = [args for name, args in agents.calls if name == "plan_pick"][0]
    assert first_pick["feedback"] is None
    assert second_pick["feedback"] == "이번 주 곡류가 많아요"
    assert dict(agents.calls)["supervisor_integrate"]["opinions"][0] == {
        "agent": "planner",
        "option_ref": "menu_2",
        "note": "채소를 채워요",
    }
    assert ("planner", "repick", "애호박전") in [
        (m["agent"], m["step"], m["choice"]) for m in messages
    ]
    assert order == ["menu:C003", "shop", "menu:C002"]


def test_openai_integration_request_includes_final_opinions_after_repick(monkeypatch):
    captured_requests = {}
    answers = {
        alternative_agents_ai.SCHEMA_ROUTE: {"route": "plan_and_shop", "note": ""},
        alternative_agents_ai.SCHEMA_SHOP: {
            "opinion": "not_recommended",
            "note": "새 재료를 사야 해요",
        },
        alternative_agents_ai.SCHEMA_REVIEW: {
            "decision": "repick",
            "note": "이번 주 곡류가 많아요",
        },
        alternative_agents_ai.SCHEMA_INTEGRATE: {
            "recommended": "menu_2",
            "alternative": "shop",
            "note": "이번 주 부족했던 채소를 먼저 제안해요",
        },
    }

    def fake_response(payload, api_key, *, timeout):
        schema = payload["text"]["format"]["name"]
        data = json.loads(payload["input"])
        captured_requests[schema] = data
        if schema == alternative_agents_ai.SCHEMA_PICK:
            if data.get("supervisor_feedback"):
                return json.dumps({"menu_ref": "menu_2", "note": "채소를 채워요"})
            return json.dumps({"menu_ref": "menu_1", "note": "확인 질문이 적어요"})
        return json.dumps(answers[schema])

    monkeypatch.setattr(alternative_agents_ai, "response_text", fake_response)
    agents = alternative_agents_ai.OpenAIAlternativeAgents("test-model", "unused-key")

    order, _ = run(agents)

    assert order == ["menu:C003", "shop", "menu:C002"]
    review_request = captured_requests[alternative_agents_ai.SCHEMA_REVIEW]
    assert review_request["picked"]["week_most_eaten"] is None
    assert review_request["picked"]["same_as_lunch"] is None
    assert review_request["other_menus"][0]["questions_more_than_picked"] == 0
    request = captured_requests[alternative_agents_ai.SCHEMA_INTEGRATE]
    assert request["task"] == "integrate"
    assert request["opinions"] == [
        {"agent": "planner", "option_ref": "menu_2", "note": "채소를 채워요"},
        {
            "agent": "shopping",
            "option_ref": "shop",
            "opinion": "not_recommended",
            "note": "새 재료를 사야 해요",
        },
        {
            "agent": "supervisor_review",
            "option_ref": "menu_1",
            "decision": "repick",
            "note": "이번 주 곡류가 많아요",
        },
    ]


@pytest.mark.parametrize(
    "override",
    [
        {"supervisor_route": {"route": "shop_only", "note": ""}},
        {"plan_pick": {"menu_ref": "menu_9", "note": ""}},
        {"shop_opinion": {"opinion": "maybe", "note": ""}},
        {"supervisor_review": {"decision": "skip", "note": ""}},
        {"supervisor_integrate": {"recommended": "menu_9", "alternative": "shop", "note": ""}},
        {"supervisor_integrate": {"recommended": "shop", "alternative": "shop", "note": ""}},
        {"plan_pick": TimeoutError("late")},
        {"shop_opinion": RuntimeError("429")},
        {"supervisor_integrate": "not a dict"},
    ],
)
def test_any_bad_answer_falls_back_to_r3_order(override):
    agents = ScriptedAgents(**override)

    order, messages = run(agents)

    assert order is None
    assert messages[-1]["source"] == "rule_fallback"


def test_repick_outside_the_remaining_menus_falls_back():
    agents = ScriptedAgents(
        supervisor_review={"decision": "repick", "note": ""},
        plan_pick=[{"menu_ref": "menu_1", "note": ""}, {"menu_ref": "menu_1", "note": ""}],
    )

    order, messages = run(agents)

    assert order is None
    assert messages[-1]["source"] == "rule_fallback"


def test_budget_used_up_stops_before_the_next_call():
    ticks = iter([0, 0, 0, 0, 0, 25, 25, 25, 25, 25, 25, 25, 25])
    agents = ScriptedAgents()

    order, messages = run(agents, clock=lambda: next(ticks))

    assert order is None
    assert messages[-1] == {
        **messages[-1],
        "agent": "code",
        "step": "fallback",
        "source": "rule_fallback",
        "error": "TimeoutError",
    }
    assert "supervisor_integrate" not in agents.names()


def test_each_call_gets_at_most_eight_seconds():
    agents = ScriptedAgents()

    run(agents)

    deadlines = [args["deadline"] for _, args in agents.calls if "deadline" in args]
    assert deadlines and all(0 < d <= a7.PER_CALL_SECONDS for d in deadlines)


def test_planning_and_shopping_run_in_parallel():
    class Slow(ScriptedAgents):
        def plan_pick(self, context, menus, *, deadline):
            time.sleep(0.3)
            return super().plan_pick(context, menus, deadline=deadline)

        def shop_opinion(self, context, items, *, deadline):
            time.sleep(0.3)
            return super().shop_opinion(context, items, deadline=deadline)

    started = time.perf_counter()
    order, _ = run(Slow())

    assert order is not None
    assert time.perf_counter() - started < 0.55


# --- graph A ------------------------------------------------------------------


class AgentTools(Tools):
    def __init__(self, *args, agents=None, **kw):
        super().__init__(*args, **kw)
        self.alternative_agents = agents


def missing_tofu(alternatives, agents):
    tools = AgentTools(
        menu([TOFU], []),
        results=[seen("tofu", "not_seen")],
        alternatives=alternatives,
        agents=agents,
    )
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": False}]})
    return tools, runner, job


def graph_state(runner, job):
    return runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values


def test_switch_off_graph_has_no_coordination_node():
    graph = build_graph_a(Tools(menu([TOFU], [])), checkpointer=InMemorySaver())

    assert "coordinate_alternatives" not in graph.get_graph().nodes


def test_switch_on_reorders_the_same_options_only():
    _, _, off = missing_tofu([TWO_MENUS_AND_SHOP], None)
    _, runner, on = missing_tofu([TWO_MENUS_AND_SHOP], ScriptedAgents())

    off_ids = [option["id"] for option in off.pending["options"]]
    on_ids = [option["id"] for option in on.pending["options"]]
    assert off_ids == ["menu:C002", "menu:C003", "shop"]
    assert on_ids == ["menu:C002", "shop", "menu:C003"]
    # Same option payloads, only the order differs; no new fields.
    assert sorted(off.pending["options"], key=lambda o: o["id"]) == sorted(
        on.pending["options"], key=lambda o: o["id"]
    )
    assert on.pending.keys() == {"kind", "options"}
    messages = graph_state(runner, on)["agent_messages"]
    assert [m["step"] for m in messages[-2:]] == ["integrate", "menu_first"]


def test_failure_shows_the_r3_order():
    _, runner, job = missing_tofu(
        [TWO_MENUS_AND_SHOP], ScriptedAgents(plan_pick=TimeoutError("late"))
    )

    assert [o["id"] for o in job.pending["options"]] == ["menu:C002", "menu:C003", "shop"]
    assert graph_state(runner, job)["agent_messages"][-1]["source"] == "rule_fallback"


def test_resume_does_not_call_the_agents_again():
    agents = ScriptedAgents()
    tools, runner, job = missing_tofu([TWO_MENUS_AND_SHOP], agents)
    calls = len(agents.calls)

    job = reply(runner, job, {"option_id": "shop"})

    assert len(agents.calls) == calls
    # Parent's choice -> A8 recheck -> A9 approval, as before.
    assert job.pending["kind"] == "approve_plan"
    (call,) = tools.a8_calls
    assert call["menu_id"] == "C001"


def test_parent_can_still_pick_a_non_recommended_option():
    _, runner, job = missing_tofu([TWO_MENUS_AND_SHOP], ScriptedAgents())

    job = reply(runner, job, {"option_id": "menu:C003"})

    assert job.pending["kind"] == "confirm_ingredients"


def test_decline_and_no_safe_menu_still_hold():
    _, runner, job = missing_tofu([TWO_MENUS_AND_SHOP], ScriptedAgents())
    job = reply(runner, job, {"option_id": None})
    assert job.result["reason"] == "alternative_declined"

    agents = ScriptedAgents()
    _, _, held = missing_tofu([NO_SAFE_MENU], agents)
    assert held.result["reason"] == "no_safe_menu"
    assert agents.calls == []


def test_single_option_round_is_logged_but_not_asked():
    agents = ScriptedAgents()
    _, runner, job = missing_tofu([WITH_EGG_MENU_AND_SHOP], agents)

    # One menu plus shopping is two options: coordinated without a planning call.
    assert "plan_pick" not in agents.names()
    assert [o["id"] for o in job.pending["options"]] == ["menu:C002", "shop"]
    picks = [m for m in graph_state(runner, job)["agent_messages"] if m["step"] == "pick"]
    assert picks[0]["source"] == "rule"


def test_second_a7_round_does_not_reuse_the_first_order():
    agents = ScriptedAgents(
        supervisor_integrate=[
            {"recommended": "menu_2", "alternative": "menu_1", "note": ""},
            RuntimeError("down"),
        ],
    )
    second = {**TWO_MENUS_AND_SHOP, "candidates": [candidate("C004", "달걀국")]}
    tools = AgentTools(
        menu([TOFU], []),
        results=[seen("tofu", "not_seen")],
        alternatives=[TWO_MENUS_AND_SHOP, second],
        agents=agents,
    )
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": False}]})
    job = reply(runner, job, {"option_id": "menu:C003"})
    job = reply(runner, job, {"items": [{"ingredient_id": "egg", "present": False}]})

    assert job.pending["kind"] == "choose_alternative"
    assert [o["id"] for o in job.pending["options"]] == ["menu:C004", "shop"]


def flow(messages):
    return [(m["point"], m["agent"], m["step"], m["source"], m["choice"]) for m in messages]


def test_record_reads_as_one_flow_from_a3_to_a9():
    tools, runner, job = missing_tofu([TWO_MENUS_AND_SHOP], ScriptedAgents())
    job = reply(runner, job, {"option_id": "shop"})
    job = reply(runner, job, {"approved": True})

    assert job.result_status == "approved"
    assert flow(graph_state(runner, job)["agent_messages"]) == [
        ("A3", "planner", "order", "rule", "두부 조림"),
        ("A4", "parent", "choose", "parent", "두부 조림"),
        ("A6", "supervisor", "decide", "rule", "ask"),
        ("A7", "supervisor", "route", "ai", "plan_and_shop"),
        ("A7", "planner", "pick", "ai", "달걀 볶음밥"),
        ("A7", "shopping", "opinion", "ai", "recommend_buy"),
        ("A7", "supervisor", "review", "ai", "accept"),
        ("A7", "supervisor", "integrate", "ai", "장보기 > 달걀 볶음밥"),
        ("A7", "code", "menu_first", "code", "달걀 볶음밥 > 장보기"),
        ("A7", "parent", "choose", "parent", "shop"),
        ("A8", "verifier", "recheck", "code", "ok"),
        ("A9", "parent", "approve", "parent", "approved"),
        ("A9", "verifier", "final_recheck", "code", "ok"),
    ]


def test_record_with_every_agent_off_keeps_rule_and_parent_steps():
    _, runner, job = missing_tofu([TWO_MENUS_AND_SHOP], None)
    job = reply(runner, job, {"option_id": None})

    assert flow(graph_state(runner, job)["agent_messages"]) == [
        ("A3", "planner", "order", "rule", "두부 조림"),
        ("A4", "parent", "choose", "parent", "두부 조림"),
        ("A6", "supervisor", "decide", "rule", "ask"),
        ("A7", "parent", "choose", "parent", "declined"),
    ]


def test_rejected_plan_is_recorded_without_a_final_recheck():
    tools = AgentTools(menu([TOFU], []), results=[seen("tofu")])
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(runner, job, {"approved": False})

    tail = flow(graph_state(runner, job)["agent_messages"])[-3:]
    assert tail == [
        ("A6", "supervisor", "decide", "rule", "done"),
        ("A8", "verifier", "recheck", "code", "ok"),
        ("A9", "parent", "approve", "parent", "rejected"),
    ]


def test_graph_runner_rejects_unoffered_ids_with_agents_on():
    _, runner, job = missing_tofu([TWO_MENUS_AND_SHOP], ScriptedAgents())

    with pytest.raises(InvalidAnswer):
        reply(runner, job, {"option_id": "menu:C999"})
