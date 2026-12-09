"""A6 supervisor agent (#328): an AI picks among moves the rules allow."""

import json
from dataclasses import dataclass, field

import pytest
from test_fridge_check import (
    CROPPED,
    DRAWER,
    EGG,
    TOFU,
    UNREADABLE,
    FakeFridgeTools,
    photo,
    reply,
    result,
    start,
    vision,
)

from app.graphs import fridge_supervisor
from app.graphs.fridge_check import MAX_FRIDGE_ROUNDS, decide
from app.tools import fridge_supervisor_ai
from app.tools.errors import VisionUnavailable
from app.tools.fridge_supervisor_ai import OpenAIFridgeSupervisor

HINTED = vision(result("tofu", "uncertain", hint=DRAWER), result("egg", "not_seen"))


@dataclass
class ScriptedSupervisor:
    """Answers in order; an Exception entry is raised. Records what it was shown."""

    answers: list = field(default_factory=list)
    calls: list = field(default_factory=list)

    def choose(self, context, options):
        self.calls.append((context, options))
        answer = self.answers[min(len(self.calls) - 1, len(self.answers) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return answer


@dataclass
class SupervisedTools(FakeFridgeTools):
    fridge_supervisor: ScriptedSupervisor | None = None


def graph_state(runner, job):
    """Checkpoint values (thread_id = job_id); the log never goes into the job ledger."""
    return runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values


def options_for(pending, vision_out, quality_reason=None, rounds=0, manual=None):
    return fridge_supervisor.fridge_options(
        pending, vision_out, quality_reason, rounds, manual=manual
    )


# --- options: only moves the rules allow ---


def test_options_list_hinted_retake_issue_retake_and_question():
    out = vision(
        result("tofu", "uncertain", hint=DRAWER), result("egg", "not_seen"), issues=[CROPPED]
    )
    options = options_for([TOFU, EGG], out)
    assert [o["option_id"] for o in options] == ["retake_1", "retake_2", "ask_parent"]
    assert options[0]["decision"] == {
        "action": "retake",
        "target": DRAWER,
        "reason": "partially_occluded",
    }
    assert options[1]["decision"]["target"] == {"fridge_zone": None, "frame_region": "lower_right"}
    assert options[2]["decision"] == {
        "action": "ask",
        "final": False,
        "ingredient_ids": ["tofu", "egg"],
    }


def test_the_rule_choice_is_always_one_of_the_options():
    for out in (HINTED, vision(result("tofu", "not_seen"), issues=[CROPPED])):
        rule = decide([TOFU, EGG], out, None, 0)
        assert rule in [o["decision"] for o in options_for([TOFU, EGG], out)]


@pytest.mark.parametrize(
    "out, quality_reason, rounds",
    [
        (HINTED, None, MAX_FRIDGE_ROUNDS),  # budget used -> final question only
        (None, "vision_unavailable", 0),
        (None, "photo_unavailable", 0),
        (None, "blurry", 0),  # failed quality check -> full-frame retake by rule
        (UNREADABLE, None, 0),
        (vision(result("tofu", "not_seen")), None, 0),  # no hint, no issue -> question
        (vision(result("tofu", "uncertain")), None, 0),  # #322: hint cleared -> question
    ],
)
def test_no_options_when_the_rules_leave_one_move(out, quality_reason, rounds):
    assert options_for([TOFU], out, quality_reason, rounds) == []


def test_no_options_when_nothing_from_the_photo_is_pending():
    assert options_for([], HINTED, manual=[EGG]) == []


def test_ai_sees_names_and_states_only():
    context = fridge_supervisor.supervisor_context([TOFU, EGG], HINTED, 1)
    assert context["rounds_left"] == MAX_FRIDGE_ROUNDS - 1
    assert [i["name"] for i in context["unsettled_ingredients"]] == ["두부", "달걀"]
    text = json.dumps(context, ensure_ascii=False)
    assert "tofu" not in text and "household" not in text and "image" not in text


# --- graph: pick, fallback, budget, screen contract ---


def test_ai_pick_asks_instead_of_retaking_and_counts_like_the_rules():
    supervisor = ScriptedSupervisor([{"option_id": "ask_parent", "note": "다시 찍어도 어려워요"}])
    tools = SupervisedTools(visions=[HINTED], fridge_supervisor=supervisor)
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
    assert job.pending["kind"] == "confirm_ingredients"
    assert job.pending["final"] is False
    # The AI note is for evaluation only: never in the screen payload, no #327 reason.
    assert "reason" not in job.pending
    assert "다시 찍어도" not in json.dumps(job.pending, ensure_ascii=False)
    state = graph_state(runner, job)
    assert state["fridge_rounds"] == 1
    [entry] = state["supervisor_decisions"]
    assert entry["source"] == "ai"
    assert entry["chosen_action"] == "ask"
    assert entry["rule_action"] == "retake:produce_drawer/None"
    assert entry["same_as_rule"] is False


def test_ai_retake_uses_the_vision_target():
    supervisor = ScriptedSupervisor([{"option_id": "retake_1", "note": "칸을 다시"}])
    tools = SupervisedTools(visions=[HINTED], fridge_supervisor=supervisor)
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
    assert job.pending["kind"] == "submit_fridge_image"
    assert job.pending["retake_target"] == DRAWER
    assert job.pending["retake_count"] == 1


@pytest.mark.parametrize(
    "answer",
    [
        {"option_id": "retake_9", "note": ""},  # not offered
        {"option_id": "done", "note": ""},
        "ask_parent",  # not an object
        VisionUnavailable("timeout"),
        ValueError("incomplete"),
    ],
)
def test_any_failure_keeps_the_rule_decision(answer):
    supervisor = ScriptedSupervisor([answer])
    tools = SupervisedTools(visions=[HINTED], fridge_supervisor=supervisor)
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
    assert job.pending["kind"] == "submit_fridge_image"
    assert job.pending["retake_target"] == DRAWER
    state = graph_state(runner, job)
    assert state["supervisor_decisions"][0]["source"] == "rule_fallback"


def test_no_call_when_there_is_nothing_to_choose():
    supervisor = ScriptedSupervisor([{"option_id": "ask_parent", "note": ""}])
    tools = SupervisedTools(visions=[UNREADABLE], fridge_supervisor=supervisor)
    runner, job = start(tools, [TOFU])
    for _ in range(MAX_FRIDGE_ROUNDS):
        job = photo(runner, job)
    job = photo(runner, job)
    assert job.pending["kind"] == "confirm_ingredients" and job.pending["final"] is True
    assert supervisor.calls == []
    state = graph_state(runner, job)
    assert {e["source"] for e in state["supervisor_decisions"]} == {"rule"}


def test_the_ai_cannot_go_past_the_budget():
    # Always retake: the rules still end with the final batch question.
    supervisor = ScriptedSupervisor([{"option_id": "retake_1", "note": ""}])
    tools = SupervisedTools(visions=[HINTED], fridge_supervisor=supervisor)
    runner, job = start(tools, [TOFU, EGG])
    for _ in range(MAX_FRIDGE_ROUNDS):
        job = photo(runner, job)
        assert job.pending["kind"] == "submit_fridge_image"
    job = photo(runner, job)
    assert job.pending["kind"] == "confirm_ingredients" and job.pending["final"] is True
    assert len(supervisor.calls) == MAX_FRIDGE_ROUNDS


def test_parent_answer_still_settles_after_an_ai_question():
    supervisor = ScriptedSupervisor([{"option_id": "ask_parent", "note": ""}])
    tools = SupervisedTools(visions=[HINTED], fridge_supervisor=supervisor)
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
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
    assert job.result["presence"] == {"tofu": True, "egg": False}
    assert job.result["presence_reason"] == {"tofu": "parent_yes", "egg": "parent_no"}
    assert len(supervisor.calls) == 1


def test_switch_off_leaves_no_supervisor_log():
    tools = FakeFridgeTools(visions=[HINTED])
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
    state = graph_state(runner, job)
    assert "supervisor_decisions" not in state


# --- OpenAI client: switch and request shape (no network) ---


@pytest.mark.parametrize(
    "switch, model, key, enabled",
    [
        ("", "gpt-6-luna", "sk-test", False),
        ("off", "gpt-6-luna", "sk-test", False),
        ("on", "", "sk-test", False),
        ("on", "gpt-6-luna", "", False),
        ("ON", "gpt-6-luna", "sk-test", True),
    ],
)
def test_switch_needs_on_model_and_key(monkeypatch, tmp_path, switch, model, key, enabled):
    key_file = tmp_path / "key"
    key_file.write_text(key, encoding="utf-8")
    monkeypatch.setenv("ONEEAT_SUPERVISOR_AI", switch)
    monkeypatch.setenv("ONEEAT_SUPERVISOR_AI_MODEL", model)
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_KEY_FILE", str(key_file))
    assert (OpenAIFridgeSupervisor.from_env() is not None) is enabled


def test_request_has_the_agreed_limits_and_a_closed_choice(monkeypatch):
    sent = {}

    def fake_response_text(payload, api_key, *, timeout):
        sent.update(payload=payload, timeout=timeout)
        return json.dumps({"option_id": "ask_parent", "note": "바로 물어요"})

    monkeypatch.setattr(fridge_supervisor_ai, "response_text", fake_response_text)
    client = OpenAIFridgeSupervisor("gpt-6-luna", "sk-test")
    options = [{"option_id": "retake_1"}, {"option_id": "ask_parent"}]
    assert client.choose({"rounds_left": 2}, options)["option_id"] == "ask_parent"
    payload = sent["payload"]
    assert sent["timeout"] == 8
    assert payload["max_output_tokens"] == 512
    assert payload["store"] is False
    schema = payload["text"]["format"]
    assert schema["strict"] is True and schema["name"] == "fridge_supervisor_choice"
    assert schema["schema"]["properties"]["option_id"]["enum"] == ["retake_1", "ask_parent"]
    assert "sk-test" not in json.dumps(payload)


# --- R3 review on #334 ---


def test_rule_choice_is_offered_even_for_an_issue_without_a_location():
    no_location = {"type": "blur", "fridge_zone": None, "frame_region": None}
    out = vision(result("egg", "not_seen"), issues=[no_location, CROPPED])
    rule = decide([EGG], out, None, 0)
    assert rule["target"] == {"fridge_zone": None, "frame_region": None}
    options = options_for([EGG], out)
    assert rule in [o["decision"] for o in options]
    assert [o["option_id"] for o in options] == ["retake_1", "retake_2", "ask_parent"]


def test_picking_the_rule_choice_is_logged_as_same_as_rule():
    no_location = {"type": "blur", "fridge_zone": None, "frame_region": None}
    out = vision(result("egg", "not_seen"), issues=[no_location, CROPPED])
    options = options_for([EGG], out)
    rule_id = next(o["option_id"] for o in options if o["decision"] == decide([EGG], out, None, 0))
    supervisor = ScriptedSupervisor([{"option_id": rule_id, "note": ""}])
    tools = SupervisedTools(visions=[out], fridge_supervisor=supervisor)
    runner, job = start(tools, [EGG])
    job = photo(runner, job)
    assert graph_state(runner, job)["supervisor_decisions"][0]["same_as_rule"] is True


def test_the_whole_call_has_an_8_second_style_deadline(monkeypatch):
    import time

    def slow(payload, api_key, *, timeout):
        time.sleep(0.5)
        return json.dumps({"option_id": "ask_parent", "note": ""})

    monkeypatch.setattr(fridge_supervisor_ai, "response_text", slow)
    client = OpenAIFridgeSupervisor("gpt-6-luna", "sk-test", timeout=0.05)
    started = time.perf_counter()
    with pytest.raises(TimeoutError):
        client.choose({}, [{"option_id": "retake_1"}, {"option_id": "ask_parent"}])
    assert time.perf_counter() - started < 0.4


def test_call_with_deadline_returns_a_fast_result():
    assert fridge_supervisor_ai.call_with_deadline(lambda: "ok", 1) == "ok"
