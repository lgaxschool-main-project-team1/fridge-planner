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


def test_evaluation_requires_both_smoke_reports(evaluation, tmp_path):
    resume = _write_report(evaluation, tmp_path / "resume.log", "resume")
    dinner = tmp_path / "dinner.log"
    dinner.write_text("MySQL smoke did not emit a result\n", encoding="utf-8")

    with pytest.raises(ValueError, match="exactly one result"):
        evaluation["mysql_report"](resume, dinner)
