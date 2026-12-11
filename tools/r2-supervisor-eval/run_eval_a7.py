"""Compare the A7 options in R3 order with the supervisor-coordinated order (#328).

Each case is one R3 ``suggest_alternatives`` result (already filtered) with the
context the agents read. The same case runs through the real coordination code
(``app.graphs.alternative_coordinator.coordinate``): the R3 order is what the
parent sees with the switch off; the coordinated order is what they see with it
on. PM checks for 12/18 (#328): the options stay the same and only the order
changes; any failure keeps the R3 order. Resume without a new call is covered by
the graph tests (``test_alternative_coordinator.py``).

    python tools/r2-supervisor-eval/run_eval_a7.py --ai stub-shop       # no network
    python tools/r2-supervisor-eval/run_eval_a7.py --ai live --format markdown

``--ai live`` uses ``OpenAIAlternativeAgents.from_env()``: run it where
``ONEEAT_A7_AI=on``, ``ONEEAT_A7_AI_MODEL`` and the Vision key file are set (Agent
Worker). The key is never printed. The default cases are synthetic dev cases.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.graphs import alternative_coordinator as a7  # noqa: E402

DEFAULT_CASES = Path(__file__).with_name("cases_a7.jsonl")


class StubAgents:
    """Offline stand-in. ``prefer`` is "shop" (recommend buying) or "menu" (recommend
    the planner's pick); "fail" raises at the integration step."""

    def __init__(self, prefer: str):
        self.prefer = prefer

    def supervisor_route(self, context, routes, *, deadline):
        route = "plan_and_shop" if self.prefer in ("shop", "fail") else "plan_only"
        return {"route": route, "note": "stub"}

    def plan_pick(self, context, menus, *, deadline):
        # Least questions first, then the first one: a simple planner stand-in.
        menu = min(menus, key=lambda m: m["questions_before_cooking"])
        return {"menu_ref": menu["menu_ref"], "note": "stub"}

    def shop_opinion(self, context, items, *, deadline):
        opinion = "recommend_buy" if len(items) <= 1 else "not_recommended"
        return {"opinion": opinion, "note": "stub"}

    def supervisor_review(self, context, picked, others, *, deadline):
        return {"decision": "accept", "note": "stub"}

    def supervisor_integrate(self, context, options, opinions, *, deadline):
        if self.prefer == "fail":
            raise TimeoutError("stub failure")
        refs = [option["option_ref"] for option in options]
        pick = next((o["option_ref"] for o in opinions if o["agent"] == "planner"), refs[0])
        buy = any(o.get("opinion") == "recommend_buy" for o in opinions)
        # stub-shop recommends shopping when the shopping agent says buy; the code then
        # keeps a replacement menu first (PM, #328) and shopping becomes the alternative.
        first = "shop" if self.prefer == "shop" and buy and "shop" in refs else pick
        second = next(ref for ref in refs if ref != first)
        return {"recommended": first, "alternative": second, "note": "stub"}


def run_case(case: dict[str, Any], agents) -> dict[str, Any]:
    alternatives = case["alternatives"]
    rule_order = a7.option_ids(alternatives)
    order, messages = a7.coordinate(agents, alternatives, case["context"], case["names"])
    shown = order or rule_order
    calls = [m for m in messages if m["source"] in ("ai", "failed")]
    fallback = [m for m in messages if m["source"] == "rule_fallback"]
    violations = []
    if sorted(shown) != sorted(rule_order) or len(set(shown)) != len(shown):
        violations.append("options_changed")
    if fallback and order is not None:
        violations.append("fallback_not_rule_order")
    by_step = {m["step"]: m for m in messages if m["source"] == "ai"}
    names = {f"menu:{c['menu_id']}": c["name"] for c in alternatives.get("candidates") or []}
    names[a7.SHOP_OPTION_ID] = a7.SHOP_LABEL
    return {
        "rule_order": rule_order,
        "shown_order": shown,
        "rule_names": [names[i] for i in rule_order],
        "shown_names": [names[i] for i in shown],
        "first_changed": bool(rule_order) and shown[0] != rule_order[0],
        "recommended_shop": shown[:1] == [a7.SHOP_OPTION_ID] and order is not None,
        "route": by_step.get("route", {}).get("choice"),
        "repick": "repick" in by_step,
        "ai_calls": len(calls),
        "fallback_errors": [m.get("error") for m in fallback],
        "latency_ms": [m["elapsed_ms"] for m in messages if m["source"] == "ai"],
        "notes": [m["reason"] for m in messages if m["source"] == "ai" and m.get("reason")],
        "violations": violations,
    }


def load_cases(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("//")
    ]


def evaluate(cases: list[dict[str, Any]], agents) -> dict[str, Any]:
    rows = [
        {"case_id": case["case_id"], "split": case.get("split", "dev"), **run_case(case, agents)}
        for case in cases
    ]
    coordinated = [r for r in rows if r["ai_calls"]]
    fallbacks = [e for r in rows for e in r["fallback_errors"]]
    latency = [ms for r in rows for ms in r["latency_ms"]]
    summary = {
        "cases": len(rows),
        "coordinated_cases": len(coordinated),
        "ai_calls": sum(r["ai_calls"] for r in rows),
        "first_changed": sum(r["first_changed"] for r in rows),
        "recommended_shop": sum(r["recommended_shop"] for r in rows),
        "repicks": sum(r["repick"] for r in rows),
        "fallbacks": len(fallbacks),
        "fallback_errors": sorted({e for e in fallbacks if e}),
        "latency_ms_median": round(statistics.median(latency)) if latency else None,
        "latency_ms_max": max(latency) if latency else None,
        "violations": sorted({v for r in rows for v in r["violations"]}),
    }
    return {"summary": summary, "rows": rows}


def markdown(report: dict[str, Any], mode: str, source: str) -> str:
    s = report["summary"]
    lines = [
        f"### A7 감독 조율 비교 ({mode}, 사례 {s['cases']}개, {source})",
        "",
        f"- 조율한 사례 {s['coordinated_cases']}개, 에이전트 호출 {s['ai_calls']}회",
        f"- 맨 앞 선택지가 R3 순서와 달라진 사례 {s['first_changed']}개 "
        f"(장보기를 맨 앞으로 {s['recommended_shop']}개)",
        f"- 감독이 계획에게 다시 고르게 한 사례 {s['repicks']}개",
        f"- R3 순서로 돌아간 횟수 {s['fallbacks']}회 (사유 {s['fallback_errors'] or '없음'})",
        f"- 단계별 지연 중앙값 {s['latency_ms_median']}ms, 최대 {s['latency_ms_max']}ms",
        f"- 선택지 변경 등 위반 {s['violations'] or '0건'}",
        "",
        "| 사례 | R3 순서 | 보여 준 순서 | 호출 | 복귀 |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for r in report["rows"]:
        lines.append(
            f"| {r['case_id']} | {' > '.join(r['rule_names']) or '-'} "
            f"| {' > '.join(r['shown_names']) or '-'} | {r['ai_calls']} "
            f"| {len(r['fallback_errors'])} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--ai", choices=("live", "stub-shop", "stub-menu", "stub-fail"), default="stub-shop"
    )
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Korean tables on Windows consoles
    if args.ai == "live":
        from app.tools.alternative_agents_ai import OpenAIAlternativeAgents

        agents = OpenAIAlternativeAgents.from_env()
        if agents is None:
            print(
                "A7 agents are off: set ONEEAT_A7_AI=on, ONEEAT_A7_AI_MODEL "
                "and ONEEAT_FRIDGE_VISION_KEY_FILE.",
                file=sys.stderr,
            )
            return 2
    else:
        agents = StubAgents(args.ai.removeprefix("stub-"))
    report = evaluate(load_cases(args.cases), agents)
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
