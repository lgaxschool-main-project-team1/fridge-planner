"""Print one job's ``agent_messages`` in time order (R2, #328 rehearsal record).

PM on #328: the 12/19 rehearsal shows the 12/18 execution record. R6 asked that the
screen show no internal identifiers, raw prompts or user input. ``--demo`` prints
Korean labels, menu names and agent judgments only; agent notes are cut to
``DEMO_REASON_LIMIT`` characters and hidden when they contain an expression the
service does not use (freshness, calories, intake). The default prints every field
for development.

Usage (Worker host, read-only checkpoint access):
    python -m app.jobs.agent_timeline <job_id> [--demo]
    python -m app.jobs.agent_timeline --file messages.json [--demo]

``--file`` takes a JSON list of messages or an object with ``agent_messages``.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DEMO_REASON_LIMIT = 80
# Expressions the service never uses (CLAUDE.md: no freshness, calorie or intake claims).
BLOCKED_WORDS = ("칼로리", "섭취량", "상했", "상한", "신선", "소비기한", "유통기한", "건강")

AGENTS = {
    "supervisor": "감독",
    "planner": "계획",
    "shopping": "장보기",
    "verifier": "검증",
    "parent": "부모",
    "code": "코드",
}
STEPS = {
    "order": "후보 순서",
    "choose": "선택",
    "decide": "다음 행동",
    "route": "의견 받을 에이전트",
    "pick": "대체 메뉴 선택",
    "repick": "다시 고르기",
    "opinion": "장보기 의견",
    "review": "계획안 검토",
    "reorder": "다시 정렬",
    "integrate": "의견 통합",
    "skip": "생략",
    "menu_first": "대체 메뉴 먼저",
    "stock": "등록 재고 반영",
    "fallback": "규칙으로 복귀",
    "recheck": "재검사",
    "approve": "승인",
    "final_recheck": "최종 재검사",
}
SOURCES = {
    "ai": "AI",
    "rule": "규칙",
    "rule_fallback": "규칙 복귀",
    "failed": "실패",
    "code": "코드",
    "parent": "부모",
}
CHOICES = {
    "plan_only": "계획만",
    "plan_and_shop": "계획·장보기",
    "recommend_buy": "사는 편이 나음",
    "not_recommended": "사지 않는 편이 나음",
    "accept": "받아들임",
    "repick": "다시 고르게 함",
    "reorder": "다시 정렬하게 함",
    "shop": "장보기",
    "declined": "거절",
    "ok": "통과",
    "menu_issue": "다른 메뉴 필요",
    "needs_confirmation": "부모 확인 필요",
    "approved": "승인",
    "rejected": "거절",
    "ask": "부모에게 질문",
    "ask_final": "최종 질문",
    "done": "확인 끝",
    "cannot_cook": "요리 못 해요",
    "servings_changed": "인원 변경, 다시 승인",
}


def demo_choice(choice: Any) -> str:
    if choice is None:
        return "-"
    text = str(choice)
    if text.startswith("retake:"):
        return "재촬영 요청"
    if text.startswith("held:"):
        return "보류"
    return CHOICES.get(text, text)


def demo_reason(reason: Any) -> str | None:
    if not isinstance(reason, str) or not reason.strip():
        return None
    if any(word in reason for word in BLOCKED_WORDS):
        return "(표시 생략)"
    text = " ".join(reason.split())
    return text if len(text) <= DEMO_REASON_LIMIT else text[: DEMO_REASON_LIMIT - 1] + "…"


def demo_line(index: int, message: dict[str, Any]) -> str:
    agent = AGENTS.get(message.get("agent"), "기타")
    step = STEPS.get(message.get("step"), "단계")
    source = SOURCES.get(message.get("source"), "-")
    seconds = (message.get("elapsed_ms") or 0) / 1000
    timing = f", {seconds:.1f}초" if message.get("source") == "ai" else ""
    line = (
        f"{index:>2}. [{message.get('point', '-')}] {agent} · {step} ({source}{timing})"
        f" → {demo_choice(message.get('choice'))}"
    )
    reason = demo_reason(message.get("reason"))
    return f"{line}\n      이유: {reason}" if reason else line


def dev_line(index: int, message: dict[str, Any]) -> str:
    extra = {
        key: value
        for key, value in message.items()
        if key not in {"point", "agent", "step", "choice", "reason", "source", "elapsed_ms"}
    }
    line = (
        f"{index:>2}. {message.get('point')} {message.get('agent')}.{message.get('step')}"
        f" source={message.get('source')} choice={message.get('choice')!r}"
        f" elapsed_ms={message.get('elapsed_ms')}"
    )
    if extra:
        line += " " + json.dumps(extra, ensure_ascii=False, sort_keys=True)
    if message.get("reason"):
        line += f"\n      reason: {message['reason']}"
    return line


def format_timeline(messages: list[dict[str, Any]], *, demo: bool = False) -> str:
    if not messages:
        return "기록 없음" if demo else "(no agent_messages)"
    lines = [
        (demo_line if demo else dev_line)(index, message)
        for index, message in enumerate(messages, start=1)
        if isinstance(message, dict)
    ]
    if demo:
        ai_steps = sum(1 for m in messages if isinstance(m, dict) and m.get("source") == "ai")
        fallbacks = sum(
            1 for m in messages if isinstance(m, dict) and m.get("source") == "rule_fallback"
        )
        lines.append(f"요약: AI 판단 {ai_steps}번, 규칙 복귀 {fallbacks}번")
    return "\n".join(lines)


def messages_from_json(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        data = data.get("agent_messages")
    if not isinstance(data, list):
        raise ValueError("expected a list of messages or an object with agent_messages")
    return data


def load_job_messages(job_id: str) -> list[dict[str, Any]]:
    """Read ``agent_messages`` from the job's latest MySQL checkpoint (read only)."""
    from app.db.checkpointer import open_mysql_checkpointer

    with open_mysql_checkpointer() as saver:
        found = saver.get_tuple({"configurable": {"thread_id": job_id}})
    if found is None:
        raise LookupError("no checkpoint for this job")
    return list(found.checkpoint.get("channel_values", {}).get("agent_messages") or [])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("job_id", nargs="?", help="dinner_plan job ID")
    source.add_argument("--file", type=Path, help="JSON file with agent_messages")
    parser.add_argument("--demo", action="store_true", help="rehearsal view without IDs")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.file:
            messages = messages_from_json(json.loads(args.file.read_text(encoding="utf-8")))
        else:
            messages = load_job_messages(args.job_id)
    except (LookupError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(format_timeline(messages, demo=args.demo))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
