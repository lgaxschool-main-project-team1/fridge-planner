"""A6 supervisor agent: let an AI pick the next fridge action among legal ones (#328).

The rules in ``fridge_check.decide`` stay the source of what is allowed. This
module lists every move the rules allow at a choice point, and an AI supervisor
(``FridgeSupervisor``) picks one of them. The AI never builds a move itself:

- Retake targets come only from Vision hints and photo issues. An ingredient
  without a hint is never sent to a guessed spot (R1, #328), and #322 parent-check
  items (cheese) have their hint cleared by the Tool, so they are only asked.
  The rule's own choice is always one of the options, so ``same_as_rule`` and the
  comparison tool stay exact.
- The budget (``MAX_FRIDGE_ROUNDS``), the final batch question, ``vision_unavailable``
  and ``photo_unavailable`` keep the rule result: there is nothing to choose.
- ``uncertain``/``not_seen`` stay unsettled until the parent answers; a pick only
  changes which retake or question comes next.
- Any failure (switch off, timeout, 429, bad output, unknown option) keeps the
  rule decision. The chosen decision has exactly the shape ``decide`` returns, so
  ``pending_input`` and its ``reason`` (#327) do not change.

PM decision on #328 (2026-12-09): A6 only for the 12/14 submission, one call per
choice point, no retry, up to 8 seconds and 512 output tokens.
"""

import logging
from time import perf_counter
from typing import Any, Literal, Protocol, TypedDict

from app.graphs import fridge_check as rules

logger = logging.getLogger(__name__)

Source = Literal["ai", "rule", "rule_fallback"]
# The AI note is kept for evaluation only; it is not shown on screen until R4 agrees.
NOTE_LIMIT = 200


class FridgeOption(TypedDict):
    option_id: str
    decision: dict[str, Any]
    # What the AI sees about this option: no image, household or user IDs.
    summary: dict[str, Any]


class FridgeSupervisor(Protocol):
    def choose(self, context: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any]:
        """Return {"option_id": str, "note": str}. Raise on any failure."""
        ...


def _names(items: list[dict[str, Any]]) -> dict[str, str]:
    return {item["ingredient_id"]: item.get("name") or item["ingredient_id"] for item in items}


def fridge_options(
    pending: list[dict[str, Any]],
    vision: dict[str, Any] | None,
    quality_reason: str | None,
    rounds_used: int,
    max_rounds: int = rules.MAX_FRIDGE_ROUNDS,
    manual: list[dict[str, Any]] | None = None,
) -> list[FridgeOption]:
    """Every move the rules allow here; empty when the rules leave only one move.

    Called with the same arguments as ``rules.decide``. Options exist only when a
    photo was read (``photo_quality: ok``) with budget left and some photo target
    unsettled. Then the parent can be asked now, or one of the retakes that a
    Vision hint or photo issue supports can be tried first.
    """
    if not pending or rounds_used >= max_rounds:
        return []
    if vision is None or vision.get("photo_quality") != "ok" or quality_reason is not None:
        return []
    names = _names(pending + (manual or []))
    pending_ids = [item["ingredient_id"] for item in pending]
    manual_ids = [item["ingredient_id"] for item in manual or []]
    results = {r["ingredient_id"]: r for r in vision.get("ingredient_results", [])}

    retakes: list[tuple[dict[str, Any], dict[str, Any]]] = []
    seen_targets: list[dict[str, Any]] = []

    def add_retake(target: dict[str, Any], reason: str, summary: dict[str, Any]) -> None:
        if target in seen_targets:
            return
        seen_targets.append(target)
        retakes.append(({"action": "retake", "target": dict(target), "reason": reason}, summary))

    for ingredient_id in pending_ids:
        result = results.get(ingredient_id)
        if (
            result
            and result["status"] == rules.UNCERTAIN
            and rules._has_hint(result.get("retake_hint"))
        ):
            target = {
                "fridge_zone": result["retake_hint"].get("fridge_zone"),
                "frame_region": result["retake_hint"].get("frame_region"),
            }
            add_retake(
                target,
                result["reason"],
                {"why": "ingredient_hint", "ingredient": names[ingredient_id]},
            )
    unseen = any(
        results.get(ingredient_id, {"status": rules.NOT_SEEN})["status"]
        in (rules.UNCERTAIN, rules.NOT_SEEN)
        for ingredient_id in pending_ids
    )
    if unseen:
        for issue in vision.get("photo_issues") or []:
            target = {
                "fridge_zone": issue.get("fridge_zone"),
                "frame_region": issue.get("frame_region"),
            }
            if not rules._has_hint(target):
                continue
            add_retake(target, issue["type"], {"why": "photo_issue", "issue": issue["type"]})
    # The rule's own move is always offered (R3 review on #334): rule 3 retakes the
    # first photo issue even when it has no location, which the loop above skips.
    rule = rules.decide(pending, vision, quality_reason, rounds_used, max_rounds, manual=manual)
    if rule["action"] == "retake" and rule["target"] not in seen_targets:
        add_retake(rule["target"], rule["reason"], {"why": "rule_choice", "issue": rule["reason"]})
    if not retakes:
        # Only the question is left: the rules already chose it.
        return []

    options: list[FridgeOption] = []
    for index, (decision, summary) in enumerate(retakes, start=1):
        options.append(
            {
                "option_id": f"retake_{index}",
                "decision": decision,
                "summary": {"action": "retake", "target": decision["target"], **summary},
            }
        )
    options.append(
        {
            "option_id": "ask_parent",
            "decision": {
                "action": "ask",
                "final": False,
                "ingredient_ids": pending_ids + manual_ids,
            },
            "summary": {
                "action": "ask_parent",
                "ingredients": [names[i] for i in pending_ids + manual_ids],
            },
        }
    )
    return options


def supervisor_context(
    pending: list[dict[str, Any]],
    vision: dict[str, Any],
    rounds_used: int,
    max_rounds: int = rules.MAX_FRIDGE_ROUNDS,
) -> dict[str, Any]:
    """What the AI reads: names, statuses, reasons, hints, issue types and rounds left."""
    names = _names(pending)
    results = {r["ingredient_id"]: r for r in vision.get("ingredient_results", [])}
    return {
        "rounds_left": max_rounds - rounds_used,
        "unsettled_ingredients": [
            {
                "name": names[item["ingredient_id"]],
                "status": results.get(item["ingredient_id"], {}).get("status", rules.NOT_SEEN),
                "reason": results.get(item["ingredient_id"], {}).get("reason"),
                "retake_hint": results.get(item["ingredient_id"], {}).get("retake_hint")
                or dict(rules.NO_HINT),
            }
            for item in pending
        ],
        "photo_issues": [
            {
                "type": issue.get("type"),
                "fridge_zone": issue.get("fridge_zone"),
                "frame_region": issue.get("frame_region"),
            }
            for issue in vision.get("photo_issues") or []
        ],
    }


def supervise(
    supervisor: FridgeSupervisor | None,
    rule_decision: dict[str, Any],
    options: list[FridgeOption],
    context: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return (decision, log entry). The log is None when no AI is configured."""
    if supervisor is None:
        return rule_decision, None
    entry: dict[str, Any] = {
        "point": "A6",
        "rule_action": _action_label(rule_decision),
        "options": [option["option_id"] for option in options],
    }
    if not options:
        entry.update(source="rule", chosen=entry["rule_action"])
        return rule_decision, entry
    started = perf_counter()
    try:
        answer = supervisor.choose(
            context, [{"option_id": o["option_id"], **o["summary"]} for o in options]
        )
        by_id = {option["option_id"]: option for option in options}
        option_id = answer.get("option_id") if isinstance(answer, dict) else None
        if option_id not in by_id:
            raise ValueError("unknown option")
        note = answer.get("note")
    except Exception as error:  # noqa: BLE001 - every failure keeps the rule decision
        entry.update(
            source="rule_fallback",
            chosen=entry["rule_action"],
            error=type(error).__name__,
            elapsed_ms=round((perf_counter() - started) * 1000),
        )
        logger.warning(
            "Fridge supervisor fallback error=%s elapsed_ms=%d",
            entry["error"],
            entry["elapsed_ms"],
        )
        return rule_decision, entry
    decision = dict(by_id[option_id]["decision"])
    entry.update(
        source="ai",
        chosen=option_id,
        chosen_action=_action_label(decision),
        same_as_rule=_action_label(decision) == entry["rule_action"],
        note=note[:NOTE_LIMIT] if isinstance(note, str) else None,
        elapsed_ms=round((perf_counter() - started) * 1000),
    )
    logger.info(
        "Fridge supervisor choice=%s rule=%s same=%s elapsed_ms=%d",
        entry["chosen_action"],
        entry["rule_action"],
        entry["same_as_rule"],
        entry["elapsed_ms"],
    )
    return decision, entry


def _action_label(decision: dict[str, Any]) -> str:
    """Comparable label: "retake:<zone>/<region>", "ask", "ask_final" or "done"."""
    action = decision.get("action")
    if action == "retake":
        target = decision.get("target") or {}
        return f"retake:{target.get('fridge_zone')}/{target.get('frame_region')}"
    if action == "ask":
        return "ask_final" if decision.get("final") else "ask"
    return str(action)
