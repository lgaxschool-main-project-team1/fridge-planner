"""#328 A7 comparison: same R3 alternatives in R3 order and in the coordinated order."""

import runpy
from pathlib import Path

import pytest

EVAL_FILE = Path(__file__).resolve().parents[2] / "tools/r2-supervisor-eval/run_eval_a7.py"


@pytest.fixture(scope="module")
def evaluation():
    return runpy.run_path(str(EVAL_FILE))


def _run(evaluation, prefer):
    cases = evaluation["load_cases"](evaluation["DEFAULT_CASES"])
    return evaluation["evaluate"](cases, evaluation["StubAgents"](prefer))


def _rows(report):
    return {row["case_id"]: row for row in report["rows"]}


def test_options_stay_the_same_in_every_mode(evaluation):
    for prefer in ("shop", "menu", "fail"):
        report = _run(evaluation, prefer)
        assert report["summary"]["violations"] == []
        for row in report["rows"]:
            assert sorted(row["shown_order"]) == sorted(row["rule_order"])


def test_shopping_never_leads_while_a_menu_is_offered(evaluation):
    rows = _rows(_run(evaluation, "shop"))
    # The stub recommends shopping when the shopping agent says buy; the code keeps a
    # replacement menu first (PM, #328) and shopping becomes the alternative.
    assert rows["E01_one_cheap_item"]["shown_names"][0] != "장보기"
    assert rows["E01_one_cheap_item"]["shown_names"][1] == "장보기"
    # Three items to buy: the shopping agent says no, so the planner's pick leads.
    assert rows["E02_many_items"]["shown_names"][0] != "장보기"


def test_failure_keeps_the_r3_order(evaluation):
    report = _run(evaluation, "fail")
    summary = report["summary"]
    assert summary["first_changed"] == 0
    assert summary["fallbacks"] == summary["coordinated_cases"] > 0
    assert summary["fallback_errors"] == ["TimeoutError"]
    for row in report["rows"]:
        assert row["shown_order"] == row["rule_order"]


def test_one_option_is_never_coordinated(evaluation):
    row = _rows(_run(evaluation, "shop"))["E05_shop_only"]
    assert row["ai_calls"] == 0
    assert row["shown_order"] == ["shop"]


def test_live_mode_stops_when_the_switch_is_off(evaluation, monkeypatch, capsys):
    monkeypatch.delenv("ONEEAT_A7_AI", raising=False)
    assert evaluation["main"](["--ai", "live"]) == 2
    assert "ONEEAT_A7_AI=on" in capsys.readouterr().err


def test_markdown_report_has_the_pm_checks(evaluation, capsys):
    assert evaluation["main"](["--ai", "stub-shop", "--format", "markdown"]) == 0
    out = capsys.readouterr().out
    for label in (
        "R3 순서로 돌아간 횟수",
        "선택지 변경 등 위반 0건",
        "합성 개발 사례",
        "달걀 볶음밥",
    ):
        assert label in out
    assert "menu:C002" not in out
