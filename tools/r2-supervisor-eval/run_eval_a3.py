"""Compare the A3 menu order in R3 order with the planner + supervisor order (#328).

Each case is one R3 ``rank_menus`` result (already pre-checked, R3 order) with the
context the agents read. The same case runs through the real A3 code
(``app.graphs.menu_planner.plan_order``): the R3 order is what the parent sees with
the switch off; the planned order is what they see with it on. PM checks for the
12/19 decision (#328): the menus stay the same and only the order changes; any
failure keeps the R3 order. Resume without a new call is covered by the graph
tests (``test_menu_planner.py``).

    python tools/r2-supervisor-eval/run_eval_a3.py --ai stub            # no network
    python tools/r2-supervisor-eval/run_eval_a3.py --ai live --format markdown

``--ai live`` uses ``OpenAIMenuPlanner.from_env()``: run it where
``ONEEAT_PLANNER_AI=on``, ``ONEEAT_PLANNER_AI_MODEL`` and the Vision key file are
set. The key is never printed. The default cases are synthetic dev cases.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.graphs import menu_planner as a3  # noqa: E402

DEFAULT_CASES = Path(__file__).with_name("cases_a3.jsonl")


class StubPlanner:
    """Offline stand-in for the planner and the supervisor.

    Planner: no check first, then familiar menus, otherwise R3 order. With
    supervisor feedback it moves the best balance menu to the front.
    Supervisor: send back once when the top menu's group is in today's lunch or is
    the week's most served group, or when another menu without a check carries the
    challenge vegetable. ``fail`` raises at the review.
    """

    def __init__(self, mode: str):
        self.mode = mode

    @staticmethod
    def _balance_key(context):
        lunch = set(context.get("today_lunch_food_groups") or [])
        week = context.get("week_food_group_counts") or {}
        top = max(week.values(), default=0)

        def key(menu):
            group = menu["main_food_group"]
            heavy = bool(week) and week.get(group, 0) == top
            return (
                menu["needs_check_before_approval"],
                not menu["has_challenge_vegetable"],
                group in lunch or heavy,
            )

        return key

    def order(self, context, menus):
        if context.get("supervisor_feedback"):
            ranked = sorted(menus, key=self._balance_key(context))
        else:
            ranked = sorted(menus, key=lambda m: (m["needs_check_before_approval"], m["is_new"]))
        return {"order": [m["menu_ref"] for m in ranked], "note": "stub"}

    def review(self, context, menus):
        if self.mode == "fail":
            raise TimeoutError("stub failure")
        best = sorted(menus, key=self._balance_key(context))[0]
        top = menus[0]
        if best is top or self._balance_key(context)(best) == self._balance_key(context)(top):
            return {"decision": "accept", "note": "stub"}
        return {"decision": "reorder", "note": f"stub: {best['name']}"}


def run_case(case: dict[str, Any], planner) -> dict[str, Any]:
    candidates = case["candidates"]
    ordered, entry = a3.plan_order(planner, candidates, case["context"])
    entry = entry or {}
    steps = entry.get("steps") or []
    rule_order = [c["menu_id"] for c in candidates]
    shown = [c["menu_id"] for c in ordered]
    names = {c["menu_id"]: c["name"] for c in candidates}
    by_id = {c["menu_id"]: c for c in candidates}
    vegetable = case["context"].get("challenge_vegetable")
    violations = []
    if sorted(shown) != sorted(rule_order) or len(set(shown)) != len(shown):
        violations.append("menus_changed")
    if entry.get("source") == "rule_fallback" and shown != rule_order:
        violations.append("fallback_not_rule_order")
    if any(ordered[i] is not by_id[shown[i]] for i in range(len(shown))):
        violations.append("candidate_edited")
    review = next((s for s in steps if s["step"] == "review" and s["source"] == "ai"), {})
    firsts = {
        s["step"]: (s.get("choice") or "").split(" > ")[0] for s in steps if s["source"] == "ai"
    }
    top = by_id[shown[0]] if shown else {}
    return {
        "rule_order": rule_order,
        "shown_order": shown,
        "rule_names": [names[i] for i in rule_order],
        "shown_names": [names[i] for i in shown],
        "source": entry.get("source"),
        "first_changed": bool(shown) and shown[0] != rule_order[0],
        "review": review.get("choice"),
        "reorder": review.get("choice") == "reorder",
        # Sent back, yet the reorder kept the same top menu (the A7 lesson: feedback must land).
        "feedback_ignored": "reorder" in firsts and firsts["reorder"] == firsts.get("order"),
        "total_ms": entry.get("elapsed_ms") if steps else None,
        "top_needs_check": bool(top.get("needs_confirmation")),
        "top_has_challenge": a3.has_challenge_vegetable(top, vegetable) if top else False,
        "ai_calls": sum(s["source"] in ("ai", "failed") for s in steps),
        "fallback_error": entry.get("error"),
        "latency_ms": [s["elapsed_ms"] for s in steps if s["source"] == "ai"],
        "notes": [f"{s['agent']}/{s['step']}: {s['reason']}" for s in steps if s.get("reason")],
        "violations": violations,
    }


def load_cases(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("//")
    ]


def evaluate(cases: list[dict[str, Any]], planner) -> dict[str, Any]:
    rows = [
        {"case_id": case["case_id"], "split": case.get("split", "dev"), **run_case(case, planner)}
        for case in cases
    ]
    latency = [ms for r in rows for ms in r["latency_ms"]]
    totals = [r["total_ms"] for r in rows if r["total_ms"] is not None]
    fallbacks = [r["fallback_error"] for r in rows if r["source"] == "rule_fallback"]
    summary = {
        "cases": len(rows),
        "planned_cases": sum(bool(r["ai_calls"]) for r in rows),
        "ai_calls": sum(r["ai_calls"] for r in rows),
        "first_changed": sum(r["first_changed"] for r in rows),
        "same_as_rule": sum(r["shown_order"] == r["rule_order"] for r in rows if r["ai_calls"]),
        "reorders": sum(r["reorder"] for r in rows),
        "feedback_ignored": sum(r["feedback_ignored"] for r in rows),
        "top_needs_check": sum(r["top_needs_check"] for r in rows),
        "fallbacks": len(fallbacks),
        "fallback_errors": sorted({e for e in fallbacks if e}),
        "latency_ms_median": round(statistics.median(latency)) if latency else None,
        "latency_ms_max": max(latency) if latency else None,
        "total_ms_median": round(statistics.median(totals)) if totals else None,
        "total_ms_max": max(totals) if totals else None,
        "violations": sorted({v for r in rows for v in r["violations"]}),
    }
    return {"summary": summary, "rows": rows}


def markdown(report: dict[str, Any], mode: str, source: str) -> str:
    s = report["summary"]
    lines = [
        f"### A3 계획·감독 순서 비교 ({mode}, 사례 {s['cases']}개, {source})",
        "",
        f"- 계획·감독이 본 사례 {s['planned_cases']}개, 에이전트 호출 {s['ai_calls']}회",
        f"- 맨 앞 메뉴가 R3 순서와 달라진 사례 {s['first_changed']}개 "
        f"(R3 순서 그대로 {s['same_as_rule']}개)",
        f"- 감독이 다시 정렬하게 한 사례 {s['reorders']}개 "
        f"(다시 정렬했는데 맨 앞 메뉴가 그대로인 사례 {s['feedback_ignored']}개)",
        f"- 맨 앞 메뉴가 승인 전 확인이 필요한 사례 {s['top_needs_check']}개",
        f"- R3 순서로 돌아간 횟수 {s['fallbacks']}회 (사유 {s['fallback_errors'] or '없음'})",
        f"- 단계별 지연 중앙값 {s['latency_ms_median']}ms, 최대 {s['latency_ms_max']}ms",
        f"- 부모가 기다리는 A3 전체 시간 중앙값 {s['total_ms_median']}ms, "
        f"최대 {s['total_ms_max']}ms",
        f"- 메뉴 변경 등 위반 {s['violations'] or '0건'}",
        "",
        "| 사례 | R3 순서 | 보여 준 순서 | 감독 | 호출 |",
        "| --- | --- | --- | --- | ---: |",
    ]
    for r in report["rows"]:
        lines.append(
            f"| {r['case_id']} | {' > '.join(r['rule_names'])} "
            f"| {' > '.join(r['shown_names'])} | {r['review'] or r['source'] or '-'} "
            f"| {r['ai_calls']} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ai", choices=("live", "stub", "stub-fail"), default="stub")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Korean tables on Windows consoles
    if args.ai == "live":
        from app.tools.menu_planner_ai import OpenAIMenuPlanner

        planner = OpenAIMenuPlanner.from_env()
        if planner is None:
            print(
                "A3 agents are off: set ONEEAT_PLANNER_AI=on, ONEEAT_PLANNER_AI_MODEL "
                "and ONEEAT_FRIDGE_VISION_KEY_FILE.",
                file=sys.stderr,
            )
            return 2
    else:
        planner = StubPlanner("fail" if args.ai == "stub-fail" else "ok")
    report = evaluate(load_cases(args.cases), planner)
    source = "합성 개발 사례" if args.cases == DEFAULT_CASES else args.cases.name
    if args.format == "markdown":
        print(markdown(report, args.ai, source))
    else:
        print(
            json.dumps(
                {"mode": args.ai, "cases_file": source, **report}, ensure_ascii=False, indent=2
            )
        )
    return 1 if report["summary"]["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
