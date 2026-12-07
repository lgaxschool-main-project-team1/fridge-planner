import json
import runpy
from pathlib import Path

import pytest

EVAL_FILE = Path(__file__).resolve().parents[2] / "tools/r6-backend-eval/run_eval.py"


@pytest.fixture
def evaluation():
    return runpy.run_path(str(EVAL_FILE))


def _write_report(evaluation, path, suite, *, failed_case=None):
    metrics = {
        metric: {case: case != failed_case for case in sorted(cases)}
        for metric, cases in evaluation["MYSQL_CASES"][suite].items()
    }
    summary = json.dumps({"suite": suite, "metrics": metrics})
    path.write_text(f"MySQL smoke complete\n{evaluation['PREFIX']}{summary}\n", encoding="utf-8")
    return path


def test_mysql_evaluation_separates_rate_guards_and_duplicates(evaluation, tmp_path):
    resume = _write_report(evaluation, tmp_path / "resume.log", "resume", failed_case="meal")
    dinner = _write_report(evaluation, tmp_path / "dinner.log", "dinner", failed_case="correction")

    result, passed = evaluation["mysql_report"](resume, dinner)

    assert not passed
    assert result["metrics"]["resume_accepted"]["success_rate"] == 0.75
    assert result["metrics"]["record_replay"]["duplicate_or_changed_records"] == 1
    assert result["metrics"]["resume_guards"]["failures"] == []
    assert result["metrics"]["worker_resume"]["success_rate"] == 1


@pytest.mark.parametrize("bad_report", [None, "missing", "invalid"])
def test_failed_smoke_reports_exit_code_and_preserves_other_results(
    evaluation, tmp_path, bad_report
):
    resume = _write_report(evaluation, tmp_path / "resume.log", "resume")
    dinner = tmp_path / "dinner.log"
    if bad_report == "missing":
        dinner.write_text("MySQL smoke did not emit a result\n", encoding="utf-8")
    elif bad_report == "invalid":
        dinner.write_text(evaluation["PREFIX"] + "{bad json}\n", encoding="utf-8")

    result, passed = evaluation["mysql_report"](resume, dinner, dinner_exit_code=7)

    assert not passed
    assert result["suites"] == {
        "resume": {"exit_code": 0, "result": "reported"},
        "dinner": {"exit_code": 7, "result": bad_report or "missing"},
    }
    assert result["metrics"]["resume_accepted"]["success_rate"] == 1
    assert "worker_resume" not in result["metrics"]


def test_nonzero_exit_is_failure_even_with_complete_metrics(evaluation, tmp_path):
    resume = _write_report(evaluation, tmp_path / "resume.log", "resume")
    dinner = _write_report(evaluation, tmp_path / "dinner.log", "dinner")
    result, passed = evaluation["mysql_report"](resume, dinner, resume_exit_code=3)

    assert not passed
    assert result["suites"]["resume"] == {"exit_code": 3, "result": "reported"}
    assert result["metrics"]["worker_resume"]["success_rate"] == 1


def test_markdown_export_calls_missing_metrics_unmeasured(evaluation, tmp_path):
    dinner = _write_report(evaluation, tmp_path / "dinner.log", "dinner")
    result, passed = evaluation["mysql_report"](tmp_path / "resume.log", dinner)
    markdown = evaluation["markdown_report"](result, passed=passed)

    assert not passed
    assert "| 재개 수락 | 미측정 |" in markdown
    assert "| Worker 재개 | 4 / 4 | 100.0% |" in markdown
    assert "resume: missing" in markdown


def test_markdown_safety_distinguishes_zero_cases_from_zero_violations(evaluation):
    summary = {
        "scope": "synthetic_catalog_tool_rules",
        "catalog": "demo",
        "baseline_skipped": 0,
        "splits": {
            "dev": {
                "allergy_approval": {"cases": 0, "violations": 0},
                "unconfirmed_approval": {"cases": 4, "violations": 0},
            },
        },
    }
    report = evaluation["markdown_report"](summary, passed=False)
    assert "| 개발셋 | 등록 알레르기 승인 | 0 | 미측정 |" in report
    assert "| 개발셋 | 미확인 승인 | 4 | 0 |" in report


def test_markdown_replay_reports_failed_cases_and_contiguous_status_list(evaluation, tmp_path):
    resume = _write_report(evaluation, tmp_path / "resume.log", "resume")
    dinner = _write_report(evaluation, tmp_path / "dinner.log", "dinner", failed_case="correction")
    result, passed = evaluation["mysql_report"](resume, dinner)
    report = evaluation["markdown_report"](result, passed=passed)
    assert not passed
    assert "| 기록 재전송 검사 | 2 / 3 | 실패 사례 1건 |" in report
    assert "- resume: reported (종료 코드 0)\n- dinner: reported (종료 코드 0)" in report
