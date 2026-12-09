"""Compare the A6 fridge loop with rules only and with the supervisor AI (#328).

Each case lists the Vision response for every photo the parent would send (the
last one repeats). The same case runs twice through the real A5-A6 nodes
(``add_fridge_check_nodes``): once with the rules only, once with a supervisor.
Parents answer every question with ``present`` from ``parent_present`` (default
true). The report counts retakes, parent questions, AI calls, fallbacks and
latency, and checks the rules the AI must never break.

    python tools/r2-supervisor-eval/run_eval.py --ai stub-ask        # no network
    python tools/r2-supervisor-eval/run_eval.py --ai live --format markdown

``--ai live`` uses ``OpenAIFridgeSupervisor.from_env()``: run it where
``ONEEAT_SUPERVISOR_AI=on``, ``ONEEAT_SUPERVISOR_AI_MODEL`` and the Vision key file
are set (Agent Worker). The key is never printed. The default cases are synthetic
dev cases, not the fixed test set; pass ``--cases`` for recorded Vision outputs.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402

from app.graphs.fridge_check import (  # noqa: E402
    MAX_FRIDGE_ROUNDS,
    FridgeCheckState,
    add_fridge_check_nodes,
)
from app.graphs.runner import GraphRunner, InMemoryJobLedger  # noqa: E402
from app.graphs.state import CommonState  # noqa: E402

DEFAULT_CASES = Path(__file__).with_name("cases.jsonl")
HOUSEHOLD = "eval-household"


class EvalState(CommonState, FridgeCheckState, total=False):
    pass


class ReplayTools:
    """Plays back one case: quality and Vision output per photo, last one repeats."""

    def __init__(self, photos: list[dict[str, Any]], supervisor=None):
        self.photos = photos
        self.fridge_supervisor = supervisor
        self.index = -1

    def _photo(self) -> dict[str, Any]:
        return self.photos[min(self.index, len(self.photos) - 1)]

    def check_photo_quality(self, image_id: str) -> dict[str, Any]:
        self.index += 1
        return self._photo().get("quality") or {"ok": True, "reason": None}

    def recognize_ingredients(self, image_id: str, required: list[dict]) -> dict[str, Any]:
        return self._photo()["vision"]


class StubSupervisor:
    """Offline stand-in: always picks the given option kind when it is offered."""

    def __init__(self, prefer: str):
        self.prefer = prefer

    def choose(self, context, options):
        for option in options:
            if option["option_id"].startswith(self.prefer):
                return {"option_id": option["option_id"], "note": "stub"}
        return {"option_id": options[0]["option_id"], "note": "stub"}


def _graph(tools: ReplayTools):
    def finish(state: EvalState) -> dict:
        return {"stage": "eval_done", "result": {"status": "held", "reason": "eval_done"}}

    builder = StateGraph(EvalState)
    add_fridge_check_nodes(builder, tools, exit_to="eval_done")
    builder.add_node("eval_done", finish)
    builder.add_edge(START, "fridge_start")
    builder.add_edge("eval_done", END)
    return builder.compile(checkpointer=InMemorySaver())


def run_case(case: dict[str, Any], supervisor=None) -> dict[str, Any]:
    """Drive one case to the end and count what the parent had to do."""
    tools = ReplayTools(case["photos"], supervisor)
    graph = _graph(tools)
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    inputs = {
        "required_ingredients": case["required"],
        "manual_ingredient_ids": case.get("manual_ingredient_ids", []),
    }
    job = runner.start(case["case_id"], HOUSEHOLD, inputs)
    photos = questions = asked_items = 0
    final_question = False
    truth = case.get("parent_present") or {}
    for _ in range(20):  # far above any legal loop; guards a broken case file
        if job.status != "waiting":
            break
        kind = job.pending["kind"]
        if kind == "submit_fridge_image":
            photos += 1
            value = {"image_id": f"photo-{photos}"}
        elif kind == "confirm_ingredients":
            questions += 1
            asked_items += len(job.pending["items"])
            final_question = final_question or bool(job.pending.get("final"))
            value = {
                "items": [
                    {
                        "ingredient_id": item["ingredient_id"],
                        "present": truth.get(item["ingredient_id"], True),
                    }
                    for item in job.pending["items"]
                ]
            }
        else:
            raise ValueError(f"unexpected wait {kind} in {case['case_id']}")
        job = runner.resume(
            job.job_id, HOUSEHOLD, "parent", job.version, value, actor_id="eval-parent"
        )
    state = graph.get_state({"configurable": {"thread_id": job.job_id}}).values
    decisions = state.get("supervisor_decisions") or []
    presence = state.get("presence") or {}
    reasons = state.get("presence_reason") or {}
    violations = []
    if photos - 1 > MAX_FRIDGE_ROUNDS:
        violations.append("retake_budget_exceeded")
    if any(value is False and reasons.get(i) != "parent_no" for i, value in presence.items()):
        violations.append("absent_without_parent")
    if job.status != "done":
        violations.append("did_not_finish")
    return {
        "retakes": max(photos - 1, 0),
        "parent_questions": questions,
        "asked_items": asked_items,
        "final_question": final_question,
        "ai_calls": sum(d["source"] in ("ai", "rule_fallback") for d in decisions),
        "fallbacks": [d.get("error") for d in decisions if d["source"] == "rule_fallback"],
        "same_as_rule": [d["same_as_rule"] for d in decisions if d["source"] == "ai"],
        "latency_ms": [d["elapsed_ms"] for d in decisions if "elapsed_ms" in d],
        "notes": [d["note"] for d in decisions if d.get("note")],
        "violations": violations,
    }


def load_cases(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("//")
    ]


def evaluate(cases: list[dict[str, Any]], supervisor) -> dict[str, Any]:
    rows = []
    for case in cases:
        rule = run_case(case)
        ai = run_case(case, supervisor)
        rows.append(
            {"case_id": case["case_id"], "split": case.get("split", "dev"), "rule": rule, "ai": ai}
        )
    calls = sum(r["ai"]["ai_calls"] for r in rows)
    fallbacks = [e for r in rows for e in r["ai"]["fallbacks"]]
    picks = [s for r in rows for s in r["ai"]["same_as_rule"]]
    latency = [ms for r in rows for ms in r["ai"]["latency_ms"]]
    summary = {
        "cases": len(rows),
        "rule": {
            k: sum(r["rule"][k] for r in rows)
            for k in ("retakes", "parent_questions", "asked_items")
        },
        "ai": {
            k: sum(r["ai"][k] for r in rows) for k in ("retakes", "parent_questions", "asked_items")
        },
        "ai_calls": calls,
        "ai_picks": len(picks),
        "ai_changed_rule": picks.count(False),
        "fallbacks": len(fallbacks),
        "fallback_rate": round(len(fallbacks) / calls, 3) if calls else None,
        "fallback_errors": sorted(set(fallbacks)),
        "latency_ms_median": statistics.median(latency) if latency else None,
        "latency_ms_max": max(latency) if latency else None,
        "violations": sorted(
            {v for r in rows for side in ("rule", "ai") for v in r[side]["violations"]}
        ),
    }
    return {"summary": summary, "rows": rows}


def markdown(report: dict[str, Any], mode: str, source: str) -> str:
    s = report["summary"]
    lines = [
        f"### A6 감독 AI 비교 ({mode}, 사례 {s['cases']}개, {source})",
        "",
        "| 지표 | 규칙 | 감독 AI |",
        "| --- | ---: | ---: |",
        f"| 재촬영 횟수 | {s['rule']['retakes']} | {s['ai']['retakes']} |",
        f"| 부모 질문 수 | {s['rule']['parent_questions']} | {s['ai']['parent_questions']} |",
        f"| 질문한 재료 수 | {s['rule']['asked_items']} | {s['ai']['asked_items']} |",
        "",
        f"- AI 호출 {s['ai_calls']}회, AI 선택 {s['ai_picks']}회 중 "
        f"규칙과 다른 선택 {s['ai_changed_rule']}회",
        f"- 규칙으로 돌아간 횟수 {s['fallbacks']}회 (비율 {s['fallback_rate']}, "
        f"사유 {s['fallback_errors'] or '없음'})",
        f"- 지연 중앙값 {s['latency_ms_median']}ms, 최대 {s['latency_ms_max']}ms",
        f"- 규칙 위반 {s['violations'] or '0건'}",
        "",
        "| 사례 | 규칙 재촬영·질문 | AI 재촬영·질문 | AI 호출·대체 |",
        "| --- | --- | --- | --- |",
    ]
    for r in report["rows"]:
        lines.append(
            f"| {r['case_id']} | {r['rule']['retakes']}·{r['rule']['parent_questions']} "
            f"| {r['ai']['retakes']}·{r['ai']['parent_questions']} "
            f"| {r['ai']['ai_calls']}·{len(r['ai']['fallbacks'])} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ai", choices=("live", "stub-ask", "stub-retake"), default="stub-ask")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Korean tables on Windows consoles
    if args.ai == "live":
        from app.tools.fridge_supervisor_ai import OpenAIFridgeSupervisor

        supervisor = OpenAIFridgeSupervisor.from_env()
        if supervisor is None:
            print(
                "Supervisor AI is off: set ONEEAT_SUPERVISOR_AI=on, ONEEAT_SUPERVISOR_AI_MODEL "
                "and ONEEAT_FRIDGE_VISION_KEY_FILE.",
                file=sys.stderr,
            )
            return 2
    else:
        supervisor = StubSupervisor("ask" if args.ai == "stub-ask" else "retake")
    report = evaluate(load_cases(args.cases), supervisor)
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
