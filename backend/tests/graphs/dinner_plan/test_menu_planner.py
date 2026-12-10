"""A3 planning agent (#328): an AI reorders R3's passed candidates, switch off by default."""

import json
from dataclasses import dataclass, field

import pytest
from test_menu_choice import CANDIDATE, FakeTools, start

from app.graphs import menu_planner
from app.tools import menu_planner_ai
from app.tools.errors import VisionUnavailable
from app.tools.menu_planner_ai import OpenAIMenuPlanner

A = {**CANDIDATE, "candidate_id": "C001", "menu_id": "C001", "name": "두부 채소 카레"}
B = {**CANDIDATE, "candidate_id": "C002", "menu_id": "C002", "name": "닭고기 채소볶음"}
C = {**CANDIDATE, "candidate_id": "C003", "menu_id": "C003", "name": "고등어구이", "is_new": True}


@dataclass
class ScriptedPlanner:
    answers: list = field(default_factory=list)
    calls: list = field(default_factory=list)

    def order(self, context, menus):
        self.calls.append((context, menus))
        answer = self.answers[min(len(self.calls) - 1, len(self.answers) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return answer


class PlannedTools(FakeTools):
    def __init__(self, planner=None, **kw):
        super().__init__(**kw)
        self.menu_planner = planner


def graph_state(runner, job):
    return runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values


def offered(job):
    assert job.pending["kind"] == "choose_menu"
    return [option["candidate_id"] for option in job.pending["options"]]


def test_ai_order_is_offered_with_the_same_screen_fields():
    planner = ScriptedPlanner([{"order": ["menu_3", "menu_1", "menu_2"], "note": "생선을 채워요"}])
    runner, job = start(PlannedTools(planner, candidates=[A, B, C]))
    assert offered(job) == ["C003", "C001", "C002"]
    assert set(job.pending["options"][0]) == set(
        start(FakeTools(candidates=[A, B, C]))[1].pending["options"][0]
    )
    assert "생선을" not in json.dumps(job.pending, ensure_ascii=False)
    [entry] = graph_state(runner, job)["planner_decisions"]
    assert entry["source"] == "ai"
    assert entry["rule_order"] == ["C001", "C002", "C003"]
    assert entry["chosen_order"] == ["C003", "C001", "C002"]
    assert entry["same_as_rule"] is False


def test_chosen_menu_is_the_r3_candidate_unchanged():
    planner = ScriptedPlanner([{"order": ["menu_2", "menu_1"], "note": ""}])
    runner, job = start(PlannedTools(planner, candidates=[A, B]))
    runner.resume(job.job_id, "house-1", "parent", job.version, {"candidate_id": "C002"})
    assert graph_state(runner, job)["selected_menu"] == B


@pytest.mark.parametrize(
    "answer",
    [
        {"order": ["menu_1"], "note": ""},  # drops a menu
        {"order": ["menu_1", "menu_1"], "note": ""},  # duplicate
        {"order": ["menu_1", "menu_9"], "note": ""},  # unknown
        {"order": ["menu_2", "menu_1", "menu_3"], "note": ""},  # adds a menu
        {"note": "no order"},
        "menu_2",
        VisionUnavailable("timeout"),
        ValueError("incomplete"),
    ],
)
def test_any_failure_keeps_the_r3_order(answer):
    runner, job = start(PlannedTools(ScriptedPlanner([answer]), candidates=[A, B]))
    assert offered(job) == ["C001", "C002"]
    assert graph_state(runner, job)["planner_decisions"][0]["source"] == "rule_fallback"


def test_one_candidate_needs_no_call():
    planner = ScriptedPlanner([{"order": ["menu_1"], "note": ""}])
    runner, job = start(PlannedTools(planner, candidates=[A]))
    assert offered(job) == ["C001"]
    assert planner.calls == []
    assert graph_state(runner, job)["planner_decisions"][0]["source"] == "rule"


def test_no_candidate_still_holds_without_a_call():
    planner = ScriptedPlanner([{"order": [], "note": ""}])
    runner, job = start(PlannedTools(planner, candidates=[]))
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "no_candidate"
    assert planner.calls == []


def test_ranking_tool_is_still_called_once():
    tools = PlannedTools(
        ScriptedPlanner([{"order": ["menu_2", "menu_1"], "note": ""}]), candidates=[A, B]
    )
    start(tools)
    assert [name for name, _ in tools.calls].count("rank_menus") == 1


def test_switch_off_keeps_r3_order_and_no_log():
    runner, job = start(FakeTools(candidates=[A, B, C]))
    assert offered(job) == ["C001", "C002", "C003"]
    assert "planner_decisions" not in graph_state(runner, job)


def test_ai_sees_no_ids_or_allergy_text():
    planner = ScriptedPlanner([{"order": ["menu_1", "menu_2"], "note": ""}])
    start(PlannedTools(planner, candidates=[A, B]))
    context, menus = planner.calls[0]
    text = json.dumps([context, menus], ensure_ascii=False)
    assert "C001" not in text and "house-1" not in text and "우유" not in text
    assert [m["menu_ref"] for m in menus] == ["menu_1", "menu_2"]
    assert set(context) == {
        "today_lunch_food_groups",
        "week_food_group_counts",
        "challenge_vegetable",
    }


BROCCOLI = {"ingredient_id": "broccoli", "name": "브로콜리", "pantry": False}


@pytest.mark.parametrize(
    ("candidate", "vegetable", "expected"),
    [
        ({"photo_targets": [BROCCOLI], "manual_ingredients": []}, "브로콜리", True),
        ({"photo_targets": [], "manual_ingredients": [BROCCOLI]}, "브로콜리", True),
        ({"photo_targets": [BROCCOLI], "manual_ingredients": []}, "당근", False),
        ({"photo_targets": [BROCCOLI], "manual_ingredients": []}, None, False),
        ({}, "브로콜리", False),
    ],
)
def test_challenge_flag_comes_from_r3_ingredients(candidate, vegetable, expected):
    assert menu_planner.has_challenge_vegetable(candidate, vegetable) is expected


def test_ai_sees_the_code_computed_challenge_flag():
    with_broccoli = {**A, "photo_targets": [BROCCOLI], "manual_ingredients": []}
    without = {**B, "photo_targets": [], "manual_ingredients": []}
    menus = menu_planner.planner_menus([with_broccoli, without], "브로콜리")
    assert [m["has_challenge_vegetable"] for m in menus] == [True, False]
    assert [m["has_challenge_vegetable"] for m in menu_planner.planner_menus([with_broccoli])] == [
        False
    ]


def test_plan_order_sends_the_flag_for_the_context_vegetable():
    planner = ScriptedPlanner([{"order": ["menu_2", "menu_1"], "note": ""}])
    with_broccoli = {**A, "photo_targets": [BROCCOLI], "manual_ingredients": []}
    menu_planner.plan_order(planner, [with_broccoli, B], {"challenge_vegetable": "브로콜리"})
    _, menus = planner.calls[0]
    assert menus[0]["has_challenge_vegetable"] is True


def test_plan_order_without_planner_returns_input():
    assert menu_planner.plan_order(None, [A, B], {}) == ([A, B], None)


# --- OpenAI client: switch and request shape (no network) ---


@pytest.mark.parametrize(
    "switch, model, enabled",
    [("", "gpt-6-luna", False), ("on", "", False), ("on", "gpt-6-luna", True)],
)
def test_switch_needs_on_and_model(monkeypatch, tmp_path, switch, model, enabled):
    key_file = tmp_path / "key"
    key_file.write_text("sk-test", encoding="utf-8")
    monkeypatch.setenv("ONEEAT_PLANNER_AI", switch)
    monkeypatch.setenv("ONEEAT_PLANNER_AI_MODEL", model)
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_KEY_FILE", str(key_file))
    assert (OpenAIMenuPlanner.from_env() is not None) is enabled


def test_request_has_the_agreed_limits(monkeypatch):
    sent = {}

    def fake_response_text(payload, api_key, *, timeout):
        sent.update(payload=payload, timeout=timeout)
        return json.dumps({"order": ["menu_2", "menu_1"], "note": ""})

    monkeypatch.setattr(menu_planner_ai, "response_text", fake_response_text)
    client = OpenAIMenuPlanner("gpt-6-luna", "sk-test")
    menus = [{"menu_ref": "menu_1"}, {"menu_ref": "menu_2"}]
    assert client.order({}, menus)["order"] == ["menu_2", "menu_1"]
    payload = sent["payload"]
    assert sent["timeout"] == 8 and payload["max_output_tokens"] == 512
    assert payload["store"] is False
    schema = payload["text"]["format"]
    assert schema["strict"] is True and schema["name"] == "menu_planner_order"
    assert schema["schema"]["properties"]["order"]["items"]["enum"] == ["menu_1", "menu_2"]


# --- R3 review on #334: the vegetable R3 ranks with ---


@pytest.mark.parametrize(
    "conditions, expected",
    [
        ({"challenge": {"vegetable": "브로콜리"}}, "브로콜리"),
        (
            {"challenge": {"vegetable": "브로콜리"}, "preferences": {"skip_challenge_today": True}},
            None,
        ),
        ({"challenge": {"vegetable": "브로콜리"}, "servings": {"adults": 2, "children": 0}}, None),
        ({"challenge": "브로콜리"}, None),
        ({}, None),
    ],
)
def test_challenge_vegetable_matches_r3_conditions(conditions, expected):
    assert menu_planner.challenge_vegetable(conditions) == expected


def test_challenge_vegetable_agrees_with_r3_parse():
    from app.planning.catalog import load_catalog
    from app.planning.conditions import parse

    catalog = load_catalog()
    for conditions in (
        {"challenge": {"vegetable": "브로콜리"}},
        {"challenge": {"vegetable": "브로콜리"}, "preferences": {"skip_challenge_today": True}},
        {"challenge": {"vegetable": "브로콜리"}, "servings": {"adults": 2, "children": 0}},
    ):
        assert menu_planner.challenge_vegetable(conditions) == (
            parse(conditions, catalog).challenge_vegetable
        )
