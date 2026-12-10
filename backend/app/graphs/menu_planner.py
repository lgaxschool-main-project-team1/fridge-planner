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
  comparisons derived from lunch and week history, and the challenge vegetable name.
  No household or user ID, allergy text or photo is sent.
- The AI note is logged for evaluation only, not shown on screen (R4 to confirm).

Supervisor review (#328, same switch): the planner orders by what a parent can
cook easily (checks, familiar and new menus). When the client also offers
``review``, the supervisor checks the planner's top menu against what the planner
does not weigh (today's lunch and the week's food groups, the challenge vegetable)
and may send it back once with its reason; the planner then reorders the same
list. Any failure in the chain keeps the R3 order, so the planner's first order
always passes the review; the one reorder gets only the permutation check (no
second review). Each call needs ``PER_CALL_SECONDS`` left in
``BUDGET_SECONDS``; otherwise the chain stops and the R3 order is kept.
"""

import logging
from collections import Counter
from collections.abc import Callable
from time import perf_counter
from typing import Any, Protocol

logger = logging.getLogger(__name__)

NOTE_LIMIT = 200
PER_CALL_SECONDS = 8.0  # the client's own deadline per call
BUDGET_SECONDS = 20.0  # order + review + one reorder, the parent is waiting for TOP 3
REVIEWS = ("accept", "reorder")


class MenuPlanner(Protocol):
    def order(self, context: dict[str, Any], menus: list[dict[str, Any]]) -> dict[str, Any]:
        """Return {"order": [menu_ref, ...], "note": str}. Raise on any failure.

        A client may also offer ``review(context, menus)`` with the menus in the
        planner's order, returning {"decision": "accept" | "reorder", "note": str}.
        """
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
    candidates: list[dict[str, Any]],
    vegetable: str | None = None,
    recent_menu_ids: list[str] | tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """What the AI reads per candidate; ``menu_ref`` is a per-call label, not a DB ID.

    ``recently_eaten`` splits R3's ``is_new: false`` (favorite or eaten in the last
    7 days): R3 ranks recent menus last (#287), so the planner must not lead with
    one (#359 R3 review). Only the flag is sent, never the menu ID.
    """
    recent = set(recent_menu_ids)
    return [
        {
            "menu_ref": f"menu_{index}",
            "name": candidate.get("name"),
            "main_food_group": candidate.get("main_food_group"),
            "is_new": bool(candidate.get("is_new")),
            "recently_eaten": candidate.get("menu_id") in recent,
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


def week_before_today(counts: dict[str, int] | None, lunch: list[str]) -> dict[str, int]:
    """Week counts up to yesterday: undo ``with_today_lunch`` (+1 per lunch group).

    Ranking counts today's lunch once (#86). The agents get today's lunch as its own
    field, so their ``week_food_group_counts`` ("어제까지 7일") must not count it again
    (#358 R6 review). Groups that drop to 0 are left out.
    """
    return dict(Counter(counts or {}) - Counter(lunch))


def planner_context(conditions: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    guide = state.get("lunch_food_groups") or {}
    lunch = list(guide.get("lunch") or [])
    return {
        "today_lunch_food_groups": lunch,
        "week_food_group_counts": week_before_today(state.get("food_group_counts"), lunch),
        "challenge_vegetable": challenge_vegetable(conditions),
        # Code-only: turned into ``recently_eaten`` and dropped before the AI call.
        "recent_menu_ids": list(state.get("recent_menu_ids") or []),
    }


def _week_counts(menus: list[dict[str, Any]], counts: dict[str, int]) -> dict[str, int | None]:
    has_week = max(counts.values(), default=0) > 0
    return {
        menu["menu_ref"]: counts.get(menu["main_food_group"], 0)
        if has_week and menu["main_food_group"]
        else None
        for menu in menus
    }


def _note(answer: dict[str, Any]) -> str | None:
    note = answer.get("note")
    return note[:NOTE_LIMIT] if isinstance(note, str) else None


def _checked_order(answer: dict[str, Any], refs: list[str]) -> list[str]:
    order = answer.get("order")
    if not isinstance(order, list) or sorted(order) != sorted(refs) or len(set(order)) != len(refs):
        raise ValueError("not a permutation of the offered menus")
    return order


def plan_order(
    planner: MenuPlanner | None,
    candidates: list[dict[str, Any]],
    context: dict[str, Any],
    *,
    clock: Callable[[], float] = perf_counter,
    budget: float = BUDGET_SECONDS,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Return (candidates in the chosen order, log entry). No planner: R3 order, no log.

    ``entry["steps"]`` holds one row per agent call (planner order, supervisor
    review, planner reorder) for ``agent_messages``; the entry keeps its earlier
    keys (``source``, ``rule_order``, ``chosen_order``, ``note``, ``elapsed_ms``).
    """
    if planner is None:
        return candidates, None
    menus = planner_menus(
        candidates, context.get("challenge_vegetable"), context.get("recent_menu_ids") or ()
    )
    counts = context.get("week_food_group_counts") or {}
    week = _week_counts(menus, counts)
    most_eaten = max(counts.values(), default=0)
    lunch = context.get("today_lunch_food_groups") or []
    for menu in menus:
        group = menu["main_food_group"]
        count = week[menu["menu_ref"]]
        menu["week_most_eaten"] = count == most_eaten if count is not None else None
        menu["same_as_lunch"] = group in lunch if group and lunch else None
    agent_context = {
        key: value
        for key, value in context.items()
        if key not in ("week_food_group_counts", "today_lunch_food_groups", "recent_menu_ids")
    }
    refs = [menu["menu_ref"] for menu in menus]
    names = {menu["menu_ref"]: str(menu["name"]) for menu in menus}
    rule_order = [c.get("menu_id") for c in candidates]
    entry: dict[str, Any] = {"point": "A3", "rule_order": rule_order}
    if len(candidates) < 2:
        entry.update(source="rule", chosen_order=rule_order)
        return candidates, entry
    started = clock()
    steps: list[dict[str, Any]] = []

    def call(agent: str, step: str, fn: Callable[[], Any]) -> tuple[dict[str, Any], int]:
        if clock() - started + PER_CALL_SECONDS > budget:
            raise TimeoutError("A3 budget used up")
        at = clock()
        try:
            answer = fn()
            if not isinstance(answer, dict):
                raise ValueError("answer is not an object")
        except Exception as error:
            steps.append(
                {
                    "agent": agent,
                    "step": step,
                    "source": "failed",
                    "error": type(error).__name__,
                    "elapsed_ms": round((clock() - at) * 1000),
                }
            )
            raise
        return answer, round((clock() - at) * 1000)

    def logged(agent: str, step: str, choice: str, answer: dict[str, Any], ms: int) -> None:
        steps.append(
            {
                "agent": agent,
                "step": step,
                "choice": choice,
                "reason": _note(answer),
                "source": "ai",
                "elapsed_ms": ms,
            }
        )
        logger.info("A3 agent=%s step=%s choice=%s elapsed_ms=%d", agent, step, choice, ms)

    def shown(order: list[str]) -> str:
        return " > ".join(names[ref] for ref in order)

    try:
        answer, ms = call("planner", "order", lambda: planner.order(agent_context, menus))
        order = _checked_order(answer, refs)
        note = _note(answer)
        logged("planner", "order", shown(order), answer, ms)
        review = getattr(planner, "review", None)
        if review is not None:
            top_count = week[order[0]]
            by_ref = {}
            for menu in menus:
                ref = menu["menu_ref"]
                count = week[ref]
                by_ref[ref] = {
                    **menu,
                    "week_less_than_top": (
                        count < top_count if count is not None and top_count is not None else None
                    ),
                }
            in_order = [by_ref[ref] for ref in order]
            answer, ms = call("supervisor", "review", lambda: review(agent_context, in_order))
            decision = answer.get("decision")
            if decision not in REVIEWS:
                raise ValueError("review decision not offered")
            logged("supervisor", "review", decision, answer, ms)
            if decision == "reorder":
                # The planner hears why it was sent back; the menus are the same list.
                feedback = {**agent_context, "supervisor_feedback": _note(answer)}
                with_comparisons = [by_ref[ref] for ref in refs]
                answer, ms = call(
                    "planner", "reorder", lambda: planner.order(feedback, with_comparisons)
                )
                order = _checked_order(answer, refs)
                note = _note(answer)
                logged("planner", "reorder", shown(order), answer, ms)
    except Exception as error:  # noqa: BLE001 - every failure keeps the R3 order
        entry.update(
            source="rule_fallback",
            chosen_order=rule_order,
            error=type(error).__name__,
            elapsed_ms=round((clock() - started) * 1000),
            steps=steps,
        )
        logger.warning(
            "Menu planner fallback error=%s elapsed_ms=%d", entry["error"], entry["elapsed_ms"]
        )
        return candidates, entry
    by_candidate = dict(zip(refs, candidates, strict=True))
    ordered = [by_candidate[ref] for ref in order]
    chosen_order = [c.get("menu_id") for c in ordered]
    entry.update(
        source="ai",
        chosen_order=chosen_order,
        same_as_rule=chosen_order == rule_order,
        note=note,
        elapsed_ms=round((clock() - started) * 1000),
        steps=steps,
    )
    logger.info(
        "Menu planner order same=%s first_changed=%s steps=%d elapsed_ms=%d",
        entry["same_as_rule"],
        chosen_order[0] != rule_order[0],
        len(steps),
        entry["elapsed_ms"],
    )
    return ordered, entry
