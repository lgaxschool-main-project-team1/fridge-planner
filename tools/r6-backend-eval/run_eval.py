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


def _read_cases(path: Path, suite: str) -> dict[str, dict[str, bool]] | None:
    records = [
        json.loads(line.removeprefix(PREFIX))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith(PREFIX)
    ]
    if not records:
        return None
    if len(records) != 1 or not isinstance(records[0], dict) or records[0].get("suite") != suite:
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


def mysql_report(
    resume_log: Path, dinner_log: Path, *, resume_exit_code: int = 0, dinner_exit_code: int = 0
):
    observations = {}
    suites = {}
    for suite, log, exit_code in (
        ("resume", resume_log, resume_exit_code),
        ("dinner", dinner_log, dinner_exit_code),
    ):
        try:
            cases = _read_cases(log, suite)
        except FileNotFoundError:
            cases = None
        except (ValueError, OSError):
            suites[suite] = {"exit_code": exit_code, "result": "invalid"}
            continue

        suites[suite] = {"exit_code": exit_code, "result": "reported" if cases else "missing"}
        if cases is not None:
            observations.update(cases)

    metrics = {}
    for metric, cases in observations.items():
        passed = sum(cases.values())
        metrics[metric] = {
            "cases": len(cases),
            "passed": passed,
            "failures": [case for case, ok in cases.items() if not ok],
        }
    if "record_replay" in metrics:
        replay = metrics["record_replay"]
        replay["duplicate_or_changed_records"] = replay["cases"] - replay["passed"]
    for name in ("resume_accepted", "worker_resume"):
        if name in metrics:
            resume = metrics[name]
            resume["success_rate"] = resume["passed"] / resume["cases"]
    passed = all(
        suite["exit_code"] == 0 and suite["result"] == "reported" for suite in suites.values()
    ) and all(not metric["failures"] for metric in metrics.values())
    return {
        "scope": "isolated_mysql_and_in_process_worker",
        "suites": suites,
        "metrics": metrics,
    }, passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("safety")
    mysql = modes.add_parser("mysql")
    mysql.add_argument("--resume-log", type=Path, required=True)
    mysql.add_argument("--dinner-log", type=Path, required=True)
    mysql.add_argument("--resume-exit-code", type=int, default=0)
    mysql.add_argument("--dinner-exit-code", type=int, default=0)
    args = parser.parse_args()
    try:
        result, passed = (
            safety_report()
            if args.mode == "safety"
            else mysql_report(
                args.resume_log,
                args.dinner_log,
                resume_exit_code=args.resume_exit_code,
                dinner_exit_code=args.dinner_exit_code,
            )
        )
    except (ValueError, OSError) as error:
        parser.exit(1, f"평가 결과를 읽을 수 없습니다 ({type(error).__name__}).\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
