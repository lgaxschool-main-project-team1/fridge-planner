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


def test_ai_order_never_puts_an_unconfirmed_menu_above_a_family_confirmed_one():
    planner = ScriptedPlanner([{"order": ["menu_3", "menu_2", "menu_1"], "note": ""}])
    needs_check = [{**menu, "family_confirmed": False} for menu in (B, C)]
    _, job = start(PlannedTools(planner, candidates=[A, *needs_check]))
    assert offered(job) == ["C001", "C003", "C002"]


def _stocked(menu, have, missing=(), unknown=(), *, tier):
    return {
        **menu,
        "stock": {"have": list(have), "missing": list(missing), "unknown": list(unknown)},
        "stock_tier": tier,
    }


def test_ai_order_never_puts_a_less_stocked_menu_above_a_more_stocked_one():
    # #459: R3 ranked by stock; the AI may reorder only menus in the same stock tier.
    planner = ScriptedPlanner([{"order": ["menu_3", "menu_2", "menu_1"], "note": ""}])
    ready = _stocked(A, ["tofu", "carrot"], tier=0)
    one_short = _stocked(B, ["chicken"], missing=["onion"], tier=1)
    also_short = _stocked(C, ["mackerel"], missing=["radish"], tier=1)
    _, job = start(PlannedTools(planner, candidates=[ready, one_short, also_short]))
    assert offered(job) == ["C001", "C003", "C002"]


def test_family_confirmed_still_comes_before_stock():
    planner = ScriptedPlanner([{"order": ["menu_1", "menu_2", "menu_3"], "note": ""}])
    unconfirmed_ready = {**_stocked(A, ["tofu"], tier=0), "family_confirmed": False}
    confirmed_short = _stocked(B, [], missing=["chicken", "onion"], tier=1)
    confirmed_ready = _stocked(C, ["mackerel"], tier=0)
    _, job = start(
        PlannedTools(planner, candidates=[unconfirmed_ready, confirmed_short, confirmed_ready])
    )
    assert offered(job) == ["C003", "C002", "C001"]


@pytest.mark.parametrize("tools_class", [FakeTools, PlannedTools])
def test_stock_order_applies_with_the_planner_off(tools_class):
    # #459 R6 review: production runs with A3 off (ONEEAT_PLANNER_AI=off), and R3's
    # slot filling can put a low-stock menu first. The reorder runs without A3 too.
    one_short = _stocked(B, ["chicken"], missing=["onion"], tier=1)
    ready = _stocked(A, ["tofu", "carrot"], tier=0)
    unconfirmed_ready = {**_stocked(C, ["mackerel"], tier=0), "family_confirmed": False}
    _, job = start(tools_class(candidates=[unconfirmed_ready, one_short, ready]))
    assert offered(job) == ["C001", "C002", "C003"]


def test_without_stock_the_planner_off_order_is_r3s():
    _, job = start(FakeTools(candidates=[C, A, B]))
    assert offered(job) == ["C003", "C001", "C002"]


def test_stock_tier_uses_r3_value_and_defaults_to_zero():
    from app.graphs.menu_choice import stock_tier

    assert stock_tier(A) == 0  # no stock used: order unchanged
    assert stock_tier(_stocked(A, ["tofu"], ["onion"], ["carrot", "egg"], tier=1)) == 1
    assert stock_tier({**A, "stock": {"have": [], "missing": None}}) == 0
    assert stock_tier({**A, "stock_tier": None}) == 0
    assert stock_tier({**A, "stock_tier": "2"}) == 0
    for bad in (True, 1.0, -1):  # bool is an int subclass; only non-negative ints count
        assert stock_tier({**A, "stock_tier": bad}) == 0


@pytest.mark.parametrize("planner_enabled", [False, True])
def test_r3_stock_tier_preserves_higher_share_and_exposes_summary(planner_enabled):
    # 4/6 outranks 1/2 even though it has more unconfirmed ingredients.
    summary = {"have": 4, "total": 6, "missing_names": ["당근"], "unknown_count": 1}
    higher = {
        **_stocked(A, ["tofu", "egg", "onion", "potato"], ["carrot"], ["cabbage"], tier=0),
        "stock_summary": summary,
    }
    lower = _stocked(B, ["chicken"], ["onion"], tier=1)
    # Present the worse candidate first, both with and without A3.
    planner = (
        ScriptedPlanner([{"order": ["menu_1", "menu_2"], "note": ""}]) if planner_enabled else None
    )
    runner, job = start(PlannedTools(planner, candidates=[lower, higher]))
    assert offered(job) == ["C001", "C002"]
    better_option, legacy_option = job.pending["options"]
    assert better_option["stock_summary"] == summary
    assert "stock_summary" not in legacy_option
    assert "stock" not in better_option
    assert "stock_tier" not in better_option
    assert graph_state(runner, job)["candidates"][0] == higher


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
    assert set(context) == {"challenge_vegetable"}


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


def test_planner_context_keeps_today_lunch_out_of_week_counts():
    state = {
        "lunch_food_groups": {"lunch": ["단백질", "채소"]},
        "food_group_counts": {"단백질": 5, "채소": 1, "곡류": 4},
    }

    context = menu_planner.planner_context({}, state)

    assert context["today_lunch_food_groups"] == ["단백질", "채소"]
    assert context["week_food_group_counts"] == {"단백질": 4, "곡류": 4}
    assert state["food_group_counts"] == {"단백질": 5, "채소": 1, "곡류": 4}


def test_recent_menus_reach_the_ai_as_a_flag_only():
    planner = ScriptedPlanner([{"order": ["menu_1", "menu_2"], "note": ""}])
    recent = [B["menu_id"]]

    menu_planner.plan_order(planner, [A, B], {"recent_menu_ids": recent})

    context, menus = planner.calls[0]
    assert [m["recently_eaten"] for m in menus] == [False, True]
    assert "recent_menu_ids" not in context
    assert B["menu_id"] not in json.dumps([context, menus], ensure_ascii=False)


def test_planner_context_carries_recent_menus_for_the_code():
    context = menu_planner.planner_context({}, {"recent_menu_ids": ["C002"]})
    assert context["recent_menu_ids"] == ["C002"]


def test_planner_context_without_lunch_keeps_the_week():
    context = menu_planner.planner_context({}, {"food_group_counts": {"곡류": 2}})
    assert context["today_lunch_food_groups"] == []
    assert context["week_food_group_counts"] == {"곡류": 2}


def test_plan_order_sends_the_flag_for_the_context_vegetable():
    planner = ScriptedPlanner([{"order": ["menu_2", "menu_1"], "note": ""}])
    with_broccoli = {**A, "photo_targets": [BROCCOLI], "manual_ingredients": []}
    menu_planner.plan_order(planner, [with_broccoli, B], {"challenge_vegetable": "브로콜리"})
    _, menus = planner.calls[0]
    assert menus[0]["has_challenge_vegetable"] is True


def test_plan_order_without_planner_returns_input():
    assert menu_planner.plan_order(None, [A, B], {}) == ([A, B], None)


# --- Supervisor review (#328): planner order -> review -> one reorder ---


@dataclass
class ReviewedPlanner(ScriptedPlanner):
    reviews: list = field(default_factory=list)
    review_calls: list = field(default_factory=list)

    def review(self, context, menus):
        self.review_calls.append((context, menus))
        answer = self.reviews[min(len(self.review_calls) - 1, len(self.reviews) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return answer


def steps_of(entry):
    return [(row["agent"], row["step"], row["source"]) for row in entry["steps"]]


def test_review_accept_keeps_the_planner_order():
    planner = ReviewedPlanner(
        answers=[{"order": ["menu_2", "menu_1", "menu_3"], "note": "익숙한 메뉴 먼저"}],
        reviews=[{"decision": "accept", "note": "괜찮아요"}],
    )
    ordered, entry = menu_planner.plan_order(planner, [A, B, C], {})
    assert [c["candidate_id"] for c in ordered] == ["C002", "C001", "C003"]
    assert entry["source"] == "ai" and entry["note"] == "익숙한 메뉴 먼저"
    assert steps_of(entry) == [("planner", "order", "ai"), ("supervisor", "review", "ai")]
    assert len(planner.calls) == 1
    _, reviewed = planner.review_calls[0]
    assert [m["menu_ref"] for m in reviewed] == ["menu_2", "menu_1", "menu_3"]


def test_review_reorder_sends_the_reason_back_once():
    planner = ReviewedPlanner(
        answers=[
            {"order": ["menu_1", "menu_2", "menu_3"], "note": "첫 순서"},
            {"order": ["menu_3", "menu_1", "menu_2"], "note": "생선 먼저"},
        ],
        reviews=[{"decision": "reorder", "note": "이번 주 생선이 적어요"}],
    )
    ordered, entry = menu_planner.plan_order(planner, [A, B, C], {"challenge_vegetable": None})
    assert [c["candidate_id"] for c in ordered] == ["C003", "C001", "C002"]
    assert entry["note"] == "생선 먼저"
    assert len(planner.calls) == 2 and len(planner.review_calls) == 1
    first_context, first_menus = planner.calls[0]
    second_context, second_menus = planner.calls[1]
    assert "supervisor_feedback" not in first_context
    assert second_context["supervisor_feedback"] == "이번 주 생선이 적어요"
    assert second_menus == [{**menu, "week_less_than_top": None} for menu in first_menus]
    assert steps_of(entry)[-1] == ("planner", "reorder", "ai")


@pytest.mark.parametrize(
    "reviews, answers",
    [
        ([VisionUnavailable("timeout")], None),
        ([{"decision": "drop", "note": ""}], None),
        (["accept"], None),
        (
            [{"decision": "reorder", "note": ""}],
            [{"order": ["menu_2", "menu_1"], "note": ""}, {"order": ["menu_1"], "note": ""}],
        ),
        (
            [{"decision": "reorder", "note": ""}],
            [{"order": ["menu_2", "menu_1"], "note": ""}, ValueError("incomplete")],
        ),
    ],
)
def test_any_failure_in_the_chain_keeps_the_r3_order(reviews, answers):
    planner = ReviewedPlanner(
        answers=answers or [{"order": ["menu_2", "menu_1"], "note": ""}], reviews=reviews
    )
    ordered, entry = menu_planner.plan_order(planner, [A, B], {})
    assert ordered == [A, B]
    assert entry["source"] == "rule_fallback"
    assert entry["chosen_order"] == entry["rule_order"]


def test_failed_call_is_logged_as_a_step():
    planner = ReviewedPlanner(
        answers=[{"order": ["menu_2", "menu_1"], "note": ""}],
        reviews=[VisionUnavailable("timeout")],
    )
    _, entry = menu_planner.plan_order(planner, [A, B], {})
    assert steps_of(entry) == [("planner", "order", "ai"), ("supervisor", "review", "failed")]
    assert entry["steps"][-1]["error"] == "VisionUnavailable"


class StepClock:
    """Each reading moves time on by ``step`` seconds."""

    def __init__(self, step):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


def test_budget_stops_the_chain_before_a_late_call():
    planner = ReviewedPlanner(
        answers=[{"order": ["menu_2", "menu_1"], "note": ""}],
        reviews=[{"decision": "reorder", "note": "다시"}],
    )
    # Every clock reading adds 3s: order and review fit in 20s, the reorder would not.
    ordered, entry = menu_planner.plan_order(planner, [A, B], {}, clock=StepClock(3.0))
    assert ordered == [A, B]
    assert entry["source"] == "rule_fallback" and entry["error"] == "TimeoutError"
    assert len(planner.calls) == 1 and len(planner.review_calls) == 1
    assert steps_of(entry) == [("planner", "order", "ai"), ("supervisor", "review", "ai")]


def test_budget_zero_makes_no_call():
    planner = ReviewedPlanner(answers=[{"order": ["menu_2", "menu_1"], "note": ""}])
    ordered, entry = menu_planner.plan_order(planner, [A, B], {}, budget=0)
    assert ordered == [A, B] and planner.calls == []
    assert entry["error"] == "TimeoutError" and entry["steps"] == []


def test_review_rows_reach_agent_messages():
    planner = ReviewedPlanner(
        answers=[
            {"order": ["menu_1", "menu_2"], "note": ""},
            {"order": ["menu_2", "menu_1"], "note": "닭고기 먼저"},
        ],
        reviews=[{"decision": "reorder", "note": "점심과 겹쳐요"}],
    )
    runner, job = start(PlannedTools(planner, candidates=[A, B]))
    assert offered(job) == ["C002", "C001"]
    rows = [m for m in graph_state(runner, job)["agent_messages"] if m["point"] == "A3"]
    assert [(m["agent"], m["step"]) for m in rows] == [
        ("planner", "order"),
        ("supervisor", "review"),
        ("planner", "reorder"),
    ]
    assert rows[1]["choice"] == "reorder" and rows[1]["reason"] == "점심과 겹쳐요"


def test_fallback_row_follows_the_failed_step():
    planner = ReviewedPlanner(
        answers=[{"order": ["menu_2", "menu_1"], "note": ""}],
        reviews=[VisionUnavailable("timeout")],
    )
    runner, job = start(PlannedTools(planner, candidates=[A, B]))
    assert offered(job) == ["C001", "C002"]
    rows = [m for m in graph_state(runner, job)["agent_messages"] if m["point"] == "A3"]
    assert [(m["agent"], m["step"], m["source"]) for m in rows] == [
        ("planner", "order", "ai"),
        ("supervisor", "review", "failed"),
        ("code", "fallback", "rule_fallback"),
    ]


@pytest.mark.parametrize(
    ("week", "lunch", "expected"),
    [
        (
            {"곡류": 12, "단백질": 4, "채소": 12},
            ["단백질"],
            [(False, True, False), (True, False, False), (True, False, False), (None, None, None)],
        ),
        (
            {"곡류": 12, "단백질": 4, "채소": 12},
            ["곡류"],
            [(True, True, False), (False, False, True), (True, False, False), (None, None, None)],
        ),
        ({}, [], [(None, None, None)] * 4),
    ],
)
def test_supervisor_receives_computed_food_group_comparisons(week, lunch, expected):
    groups = (
        ["단백질", "곡류", "채소", None]
        if lunch == ["단백질"]
        else ["곡류", "단백질", "채소", None]
    )
    candidates = [{**A, "main_food_group": group} for group in groups]
    order = ["menu_1", "menu_2", "menu_3", "menu_4"]
    planner = ReviewedPlanner(
        answers=[{"order": order}, {"order": order}],
        reviews=[{"decision": "reorder", "note": "식품군 확인"}],
    )
    shown, _ = menu_planner.plan_order(
        planner, candidates, {"week_food_group_counts": week, "today_lunch_food_groups": lunch}
    )
    assert shown == candidates
    for context, menus in [planner.review_calls[0], planner.calls[1]]:
        assert "week_food_group_counts" not in context and "today_lunch_food_groups" not in context
        assert [
            (menu["week_most_eaten"], menu["same_as_lunch"], menu["week_less_than_top"])
            for menu in menus
        ] == expected
    assert all("week_most_eaten" not in candidate for candidate in shown)


def test_invalid_first_order_logs_code_fallback():
    planner = ReviewedPlanner(answers=[{"order": ["menu_2", "outside"]}], reviews=[])
    runner, job = start(PlannedTools(planner, candidates=[A, B]))

    assert offered(job) == ["C001", "C002"]
    rows = [m for m in graph_state(runner, job)["agent_messages"] if m["point"] == "A3"]
    assert [(m["agent"], m["step"], m["source"], m["error"]) for m in rows] == [
        ("code", "fallback", "rule_fallback", "ValueError")
    ]


def test_resume_at_a4_makes_no_more_calls():
    planner = ReviewedPlanner(
        answers=[{"order": ["menu_2", "menu_1"], "note": ""}],
        reviews=[{"decision": "accept", "note": ""}],
    )
    runner, job = start(PlannedTools(planner, candidates=[A, B]))
    runner.resume(job.job_id, "house-1", "parent", job.version, {"candidate_id": "C002"})
    assert len(planner.calls) == 1 and len(planner.review_calls) == 1
    assert graph_state(runner, job)["selected_menu"] == B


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


def test_review_request_uses_its_own_prompt_and_schema(monkeypatch):
    sent = {}

    def fake_response_text(payload, api_key, *, timeout):
        sent.update(payload=payload, timeout=timeout)
        return json.dumps({"decision": "accept", "note": ""})

    monkeypatch.setattr(menu_planner_ai, "response_text", fake_response_text)
    client = OpenAIMenuPlanner("gpt-6-luna", "sk-test")
    menus = [{"menu_ref": "menu_2"}, {"menu_ref": "menu_1"}]
    assert client.review({"challenge_vegetable": None}, menus)["decision"] == "accept"
    payload = sent["payload"]
    assert sent["timeout"] == 8 and payload["store"] is False
    schema = payload["text"]["format"]
    assert schema["name"] == "menu_supervisor_review" and schema["strict"] is True
    assert schema["schema"]["properties"]["decision"]["enum"] == ["accept", "reorder"]
    assert payload["instructions"] != client.payload({}, menus)["instructions"]
    data = json.loads(payload["input"])
    assert data["task"] == "review"
    assert [m["menu_ref"] for m in data["planner_order"]] == ["menu_2", "menu_1"]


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
