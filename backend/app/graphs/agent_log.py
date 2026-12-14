"""One record format for every agent, parent and code step of a job (R2, #328).

PM on #328: the rehearsal shows the 12/18 execution record, so the supervisor's
comparison and "A7 parent choice -> A8 recheck -> A9 approval" must read as one
flow. Every step appends one ``agent_messages`` entry to the checkpoint:

    {"point": "A3".."A9", "agent": "supervisor" | "planner" | "shopping" |
     "verifier" | "parent", "step": str, "choice": str | None,
     "reason": str | None, "source": "ai" | "rule" | "rule_fallback" | "failed" |
     "code" | "parent", "elapsed_ms": int, ...extra}

``reason`` is the agent note (at most ``NOTE_LIMIT`` characters); it is kept for
evaluation and never shown in the app. Older keys (``supervisor_decisions``,
``planner_decisions``) stay as they were.
"""

from typing import Any

NOTE_LIMIT = 200


def message(
    point: str,
    agent: str,
    step: str,
    choice: str | None,
    *,
    reason: str | None = None,
    source: str = "rule",
    elapsed_ms: int = 0,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "point": point,
        "agent": agent,
        "step": step,
        "choice": choice,
        "reason": reason[:NOTE_LIMIT] if isinstance(reason, str) else None,
        "source": source,
        "elapsed_ms": elapsed_ms,
        **extra,
    }


def appended(state: dict[str, Any], *messages: dict[str, Any]) -> list[dict[str, Any]]:
    """The job's messages with ``messages`` added at the end."""
    return [*(state.get("agent_messages") or []), *messages]


def a3_message(candidates: list[dict[str, Any]], entry: dict[str, Any] | None) -> dict:
    """A3 order shown to the parent: AI order, rule fallback or the R3 order."""
    order = " > ".join(str(c.get("name")) for c in candidates)
    if entry is None:
        return message("A3", "planner", "order", order)
    return message(
        "A3",
        "planner",
        "order",
        order,
        reason=entry.get("note"),
        source=entry.get("source", "rule"),
        elapsed_ms=entry.get("elapsed_ms", 0),
        **({"error": entry["error"]} if "error" in entry else {}),
    )


def a3_messages(candidates: list[dict[str, Any]], entry: dict[str, Any] | None) -> list[dict]:
    """A3 rows: one per agent call (order, review, reorder), then a fallback row
    when the chain fell back to the R3 order. No calls: the single order row."""
    entry = entry or {}
    steps = entry.get("steps") or []
    if not steps and entry.get("source") != "rule_fallback":
        return [a3_message(candidates, entry)]
    rows = [
        message(
            "A3",
            step["agent"],
            step["step"],
            step.get("choice"),
            reason=step.get("reason"),
            source=step["source"],
            elapsed_ms=step.get("elapsed_ms", 0),
            **({"error": step["error"]} if "error" in step else {}),
        )
        for step in steps
    ]
    if entry.get("source") == "rule_fallback":
        # The safety net is code, not the supervisor: a failed agent cannot decide.
        order = " > ".join(str(c.get("name")) for c in candidates)
        rows.append(
            message(
                "A3",
                "code",
                "fallback",
                order,
                source="rule_fallback",
                elapsed_ms=entry.get("elapsed_ms", 0),
                error=entry.get("error"),
            )
        )
    return rows


def a6_message(action: str, entry: dict[str, Any] | None, rounds_used: int) -> dict:
    """A6 move (``retake:<zone>/<region>``, ``ask``, ``ask_final`` or ``done``)."""
    if entry is None:
        return message("A6", "supervisor", "decide", action, round=rounds_used)
    return message(
        "A6",
        "supervisor",
        "decide",
        action,
        reason=entry.get("note"),
        source=entry.get("source", "rule"),
        elapsed_ms=entry.get("elapsed_ms", 0),
        round=rounds_used,
        **({"error": entry["error"]} if "error" in entry else {}),
    )
