"""A3 planning agent: let an AI order the menus R3 already passed (#328).

PM decision on #328 (2026-12-09): A3 is built now with the switch off; whether to
turn it on is decided after the A6 comparison. Scope (R3 proposal on #328): the AI
works only inside the ``rank_menus`` result.

- R3 ``rank_menus`` still filters allergy, exclusion, lunch overlap and child-split
  rules and picks at most ``CANDIDATE_LIMIT`` menus. The AI only reorders that
  list: it cannot add, drop or edit a candidate, so it never relaxes a rule.
- The call happens once, in ``propose_candidates`` (no interrupt there), so a
  resumed job never calls it again. Fewer than two candidates: no call.
- Any failure (switch off, timeout, 429, bad output, not a permutation) keeps the
  R3 order. The candidate dicts are passed through unchanged, so the A4
  ``choose_menu`` payload keeps its shape.
- The AI sees menu names, food groups, "new menu" and "needs a check" flags,
  today's lunch food groups, the week's food group counts and the challenge
  vegetable name. No household or user ID, allergy text or photo is sent.
- The AI note is logged for evaluation only, not shown on screen (R4 to confirm).
"""

import logging
from time import perf_counter
from typing import Any, Protocol

logger = logging.getLogger(__name__)

NOTE_LIMIT = 200


class MenuPlanner(Protocol):
    def order(self, context: dict[str, Any], menus: list[dict[str, Any]]) -> dict[str, Any]:
        """Return {"order": [menu_ref, ...], "note": str}. Raise on any failure."""
        ...


def has_challenge_vegetable(candidate: dict[str, Any], vegetable: str | None) -> bool:
    """True when R3 put the challenge vegetable in this menu's ingredients.

    Code decides this from the Tool result so the AI does not guess which menu can
    take the vegetable; R3 adds the challenge row only when the menu serves it.
    """
    if not vegetable:
        return False
    rows = [*(candidate.get("photo_targets") or []), *(candidate.get("manual_ingredients") or [])]
    return any(isinstance(row, dict) and row.get("name") == vegetable for row in rows)


def planner_menus(
    candidates: list[dict[str, Any]], vegetable: str | None = None
) -> list[dict[str, Any]]:
    """What the AI reads per candidate; ``menu_ref`` is a per-call label, not a DB ID."""
    return [
        {
            "menu_ref": f"menu_{index}",
            "name": candidate.get("name"),
            "main_food_group": candidate.get("main_food_group"),
            "is_new": bool(candidate.get("is_new")),
            "has_challenge_vegetable": has_challenge_vegetable(candidate, vegetable),
            "needs_check_before_approval": bool(candidate.get("needs_confirmation")),
        }
        for index, candidate in enumerate(candidates, start=1)
    ]


def challenge_vegetable(conditions: dict[str, Any]) -> str | None:
    """The vegetable R3 ranks with: None when skipped today or no child eats (R3 review).

    Mirrors ``app.planning.conditions.parse``: ``preferences.skip_challenge_today`` or
    ``servings.children == 0`` clears it, and a malformed value counts as none.
    """
    preferences = conditions.get("preferences") or {}
    servings = conditions.get("servings") or {}
    if not isinstance(preferences, dict) or preferences.get("skip_challenge_today"):
        return None
    if isinstance(servings, dict) and servings.get("children", 1) == 0:
        return None
    challenge = conditions.get("challenge")
    vegetable = challenge.get("vegetable") if isinstance(challenge, dict) else None
    return vegetable if isinstance(vegetable, str) else None


def planner_context(conditions: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    guide = state.get("lunch_food_groups") or {}
    return {
        "today_lunch_food_groups": list(guide.get("lunch") or []),
        "week_food_group_counts": dict(state.get("food_group_counts") or {}),
        "challenge_vegetable": challenge_vegetable(conditions),
    }


def plan_order(
    planner: MenuPlanner | None,
    candidates: list[dict[str, Any]],
    context: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Return (candidates in the chosen order, log entry). No planner: R3 order, no log."""
    if planner is None:
        return candidates, None
    menus = planner_menus(candidates, context.get("challenge_vegetable"))
    refs = [menu["menu_ref"] for menu in menus]
    rule_order = [c.get("menu_id") for c in candidates]
    entry: dict[str, Any] = {"point": "A3", "rule_order": rule_order}
    if len(candidates) < 2:
        entry.update(source="rule", chosen_order=rule_order)
        return candidates, entry
    started = perf_counter()
    try:
        answer = planner.order(context, menus)
        order = answer.get("order") if isinstance(answer, dict) else None
        if (
            not isinstance(order, list)
            or sorted(order) != sorted(refs)
            or len(set(order)) != len(refs)
        ):
            raise ValueError("not a permutation of the offered menus")
        note = answer.get("note")
    except Exception as error:  # noqa: BLE001 - every failure keeps the R3 order
        entry.update(
            source="rule_fallback",
            chosen_order=rule_order,
            error=type(error).__name__,
            elapsed_ms=round((perf_counter() - started) * 1000),
        )
        logger.warning(
            "Menu planner fallback error=%s elapsed_ms=%d", entry["error"], entry["elapsed_ms"]
        )
        return candidates, entry
    by_ref = dict(zip(refs, candidates, strict=True))
    ordered = [by_ref[ref] for ref in order]
    chosen_order = [c.get("menu_id") for c in ordered]
    entry.update(
        source="ai",
        chosen_order=chosen_order,
        same_as_rule=chosen_order == rule_order,
        note=note[:NOTE_LIMIT] if isinstance(note, str) else None,
        elapsed_ms=round((perf_counter() - started) * 1000),
    )
    logger.info(
        "Menu planner order same=%s first_changed=%s elapsed_ms=%d",
        entry["same_as_rule"],
        chosen_order[0] != rule_order[0],
        entry["elapsed_ms"],
    )
    return ordered, entry
