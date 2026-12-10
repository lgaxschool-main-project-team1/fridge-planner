"""#328 comparison tool: same Vision responses through rules-only and supervised A6."""

import runpy
from pathlib import Path

import pytest

EVAL_FILE = Path(__file__).resolve().parents[2] / "tools/r2-supervisor-eval/run_eval.py"


@pytest.fixture(scope="module")
def evaluation():
    return runpy.run_path(str(EVAL_FILE))


def _cases(evaluation):
    return evaluation["load_cases"](evaluation["DEFAULT_CASES"])


def test_stub_retake_matches_the_rules_exactly(evaluation):
    report = evaluation["evaluate"](_cases(evaluation), evaluation["StubSupervisor"]("retake"))
    summary = report["summary"]
    assert summary["rule"] == summary["ai"]
    assert summary["fallbacks"] == 0 and summary["violations"] == []


def test_stub_ask_trades_retakes_for_questions_without_breaking_rules(evaluation):
    report = evaluation["evaluate"](_cases(evaluation), evaluation["StubSupervisor"]("ask"))
    summary = report["summary"]
    assert summary["ai"]["retakes"] < summary["rule"]["retakes"]
    assert summary["ai_changed_rule"] > 0
    assert summary["violations"] == []


def test_failing_supervisor_falls_back_to_the_rules(evaluation):
    class Broken:
        def choose(self, context, options):
            raise TimeoutError("slow")

    report = evaluation["evaluate"](_cases(evaluation), Broken())
    summary = report["summary"]
    assert summary["rule"] == summary["ai"]
    assert summary["fallbacks"] == summary["ai_calls"] > 0
    assert summary["fallback_rate"] == 1
    assert summary["fallback_errors"] == ["TimeoutError"]


def test_cases_without_a_choice_never_call_the_ai(evaluation):
    rows = {
        r["case_id"]: r
        for r in evaluation["evaluate"](_cases(evaluation), evaluation["StubSupervisor"]("ask"))[
            "rows"
        ]
    }
    assert rows["D05_cheese_parent_check"]["ai"]["ai_calls"] == 0
    assert rows["D06_all_confirmed"]["ai"]["ai_calls"] == 0


def test_live_mode_stops_when_the_switch_is_off(evaluation, monkeypatch, capsys):
    monkeypatch.delenv("ONEEAT_SUPERVISOR_AI", raising=False)
    assert evaluation["main"](["--ai", "live"]) == 2
    assert "ONEEAT_SUPERVISOR_AI=on" in capsys.readouterr().err


def test_markdown_report_has_the_pm_metrics(evaluation, capsys):
    assert evaluation["main"](["--ai", "stub-ask", "--format", "markdown"]) == 0
    out = capsys.readouterr().out
    for label in (
        "재촬영 횟수",
        "부모 질문 수",
        "규칙으로 돌아간 횟수",
        "지연 중앙값",
        "합성 개발 사례",
    ):
        assert label in out
