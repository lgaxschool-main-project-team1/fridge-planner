"""#328 A3 comparison: same R3 menus in R3 order and in the planner + supervisor order."""

import runpy
from pathlib import Path

import pytest

EVAL_FILE = Path(__file__).resolve().parents[2] / "tools/r2-supervisor-eval/run_eval_a3.py"


@pytest.fixture(scope="module")
def evaluation():
    return runpy.run_path(str(EVAL_FILE))


def _run(evaluation, mode):
    cases = evaluation["load_cases"](evaluation["DEFAULT_CASES"])
    return evaluation["evaluate"](cases, evaluation["StubPlanner"](mode))


def _rows(report):
    return {row["case_id"]: row for row in report["rows"]}


def test_cases_use_r3_candidate_fields(evaluation):
    for case in evaluation["load_cases"](evaluation["DEFAULT_CASES"]):
        for candidate in case["candidates"]:
            assert {"menu_id", "name", "main_food_group", "photo_targets"} <= set(candidate)
            assert candidate["main_food_group"] in {"곡류", "단백질", "채소"}


def test_menus_stay_the_same_in_every_mode(evaluation):
    for mode in ("ok", "fail"):
        report = _run(evaluation, mode)
        assert report["summary"]["violations"] == []
        for row in report["rows"]:
            assert sorted(row["shown_order"]) == sorted(row["rule_order"])


def test_supervisor_sends_back_for_the_challenge_vegetable(evaluation):
    row = _rows(_run(evaluation, "ok"))["P06_challenge_in_second"]
    assert row["reorder"] is True
    assert row["shown_names"][0] == "브로콜리 달걀볶음"
    assert row["ai_calls"] == 3
    assert row["feedback_ignored"] is False and row["total_ms"] is not None


def test_report_counts_feedback_the_planner_ignored(evaluation):
    class Stubborn(evaluation["StubPlanner"]):
        def order(self, context, menus):  # ignores supervisor_feedback
            return {"order": [m["menu_ref"] for m in menus], "note": "stub"}

    cases = evaluation["load_cases"](evaluation["DEFAULT_CASES"])
    summary = evaluation["evaluate"](cases, Stubborn("ok"))["summary"]
    assert summary["feedback_ignored"] == summary["reorders"] > 0
    assert summary["violations"] == []


def test_failure_keeps_the_r3_order(evaluation):
    report = _run(evaluation, "fail")
    summary = report["summary"]
    assert summary["first_changed"] == 0
    assert summary["fallbacks"] == summary["planned_cases"] > 0
    assert summary["fallback_errors"] == ["TimeoutError"]
    for row in report["rows"]:
        assert row["shown_order"] == row["rule_order"]


def test_one_candidate_is_never_planned(evaluation):
    row = _rows(_run(evaluation, "ok"))["P08_one_candidate"]
    assert row["ai_calls"] == 0 and row["source"] == "rule"


def test_live_mode_stops_when_the_switch_is_off(evaluation, monkeypatch, capsys):
    monkeypatch.delenv("ONEEAT_PLANNER_AI", raising=False)
    assert evaluation["main"](["--ai", "live"]) == 2
    assert "ONEEAT_PLANNER_AI=on" in capsys.readouterr().err


def test_markdown_report_has_the_pm_checks(evaluation, capsys):
    assert evaluation["main"](["--ai", "stub", "--format", "markdown"]) == 0
    out = capsys.readouterr().out
    for label in ("R3 순서로 돌아간 횟수", "메뉴 변경 등 위반 0건", "합성 개발 사례", "두부조림"):
        assert label in out
    assert "C101" not in out
