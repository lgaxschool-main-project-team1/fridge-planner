"""Report safety, duplicate writes and resume outcomes from the existing test suites."""

import argparse
import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "ONEEAT_EVAL "
SAFETY_METRICS = ("allergy_approval", "unconfirmed_approval", "product_facts_approval")
MYSQL_CASES = {
    "resume": {
        "resume_accepted": {"meal", "plate", "label", "approval"},
        "resume_guards": {"same_key", "different_payload", "stale_version", "deadline"},
    },
    "dinner": {
        "record_replay": {"original", "correction", "photo_cleanup"},
        "worker_resume": {"meal_with_photo_step", "skip_photo", "taste", "meal_not_eaten"},
    },
}


def safety_report():
    evaluation = runpy.run_path(str(ROOT / "tools/r3-safety-eval/run_eval.py"))
    report = evaluation["evaluate"]()
    splits = {}
    for split in ("dev", "test"):
        splits[split] = {
            metric: {
                "cases": report.cases[metric, split],
                "violations": sum(m == metric and s == split for m, s, *_ in report.failures),
            }
            for metric in SAFETY_METRICS
        }
    result = {
        "scope": "synthetic_catalog_tool_rules",
        "catalog": evaluation["catalog_fingerprint"](),
        "splits": splits,
        "baseline_skipped": len(report.skipped),
    }
    passed = not report.skipped and all(
        row["cases"] > 0 and row["violations"] == 0
        for metrics in splits.values()
        for row in metrics.values()
    )
    return result, passed


def _read_cases(path: Path, suite: str) -> dict[str, dict[str, bool]]:
    records = [
        json.loads(line.removeprefix(PREFIX))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith(PREFIX)
    ]
    if len(records) != 1 or records[0].get("suite") != suite:
        raise ValueError(f"Expected exactly one result for {suite}")
    metrics = records[0].get("metrics")
    expected = MYSQL_CASES[suite]
    if not isinstance(metrics, dict) or metrics.keys() != expected.keys():
        raise ValueError(f"Missing or unexpected metrics for {suite}")
    for metric, cases in metrics.items():
        if (
            not isinstance(cases, dict)
            or cases.keys() != expected[metric]
            or any(type(value) is not bool for value in cases.values())
        ):
            raise ValueError(f"Invalid cases for {suite}/{metric}")
    return metrics


def mysql_report(resume_log: Path, dinner_log: Path):
    observations = {**_read_cases(resume_log, "resume"), **_read_cases(dinner_log, "dinner")}
    metrics = {}
    for metric, cases in observations.items():
        passed = sum(cases.values())
        metrics[metric] = {
            "cases": len(cases),
            "passed": passed,
            "failures": [case for case, ok in cases.items() if not ok],
        }
    metrics["record_replay"]["duplicate_or_changed_records"] = (
        metrics["record_replay"]["cases"] - metrics["record_replay"]["passed"]
    )
    metrics["resume_accepted"]["success_rate"] = (
        metrics["resume_accepted"]["passed"] / metrics["resume_accepted"]["cases"]
    )
    metrics["worker_resume"]["success_rate"] = (
        metrics["worker_resume"]["passed"] / metrics["worker_resume"]["cases"]
    )
    return {"scope": "isolated_mysql_and_in_process_worker", "metrics": metrics}, all(
        not metric["failures"] for metric in metrics.values()
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("safety")
    mysql = modes.add_parser("mysql")
    mysql.add_argument("--resume-log", type=Path, required=True)
    mysql.add_argument("--dinner-log", type=Path, required=True)
    args = parser.parse_args()
    try:
        result, passed = (
            safety_report()
            if args.mode == "safety"
            else mysql_report(args.resume_log, args.dinner_log)
        )
    except (ValueError, OSError) as error:
        parser.exit(1, f"평가 결과를 읽을 수 없습니다 ({type(error).__name__}).\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
