"""A7 coordination: the supervisor merges planning and shopping opinions (R2, #328).

PM decision on #328 (2026-12-09): built with the switch off, a candidate for the
12/19 rehearsal, turned on separately from A3. Scope agreed there:

- R3 ``suggest_alternatives`` still runs once and filters lunch overlap, allergy
  and exclusions. Agents only work inside its result: the replacement menus it
  passed and the shopping list its Tool computed.
- Steps: (1) supervisor picks which agents to ask, (2) planning picks one
  replacement, (3) shopping gives an opinion on buying (parallel with 2),
  (4) supervisor accepts the pick or asks planning to pick again once from the
  menus already received, (5) supervisor names a recommended option and an
  alternative, (6) code moves those two to the front. Nothing is added, dropped
  or edited, and the ``choose_alternative`` payload keeps its shape.
- One call per step, no retry, 8 seconds per call and ``BUDGET_SECONDS`` for the
  whole coordination. Any failure keeps the R3 order (``rule_fallback``).
- The parent still chooses; A8 rechecks the choice and A9 asks for approval.
- Each step is logged as an ``agent_messages`` entry for the rehearsal record.
  Agent notes are not shown in the app (PM, #328).
- The agents see menu names, food groups, "new menu", question counts, the
  missing ingredient names, lunch and week food groups and the challenge
  vegetable. No household or user ID, allergy text or photo is sent.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Any, Protocol

from app.graphs import agent_log
from app.graphs.menu_planner import (
    challenge_vegetable,
    has_challenge_vegetable,
    week_before_today,
)

logger = logging.getLogger(__name__)

SHOP_OPTION_ID = "shop"
SHOP_REF = "shop"
# Readable name of the shopping option in ``agent_messages`` (rehearsal record).
SHOP_LABEL = "장보기"
PER_CALL_SECONDS = 8.0
BUDGET_SECONDS = 20.0
# A call needs at least this much of the budget left to be worth starting.
MIN_CALL_SECONDS = 1.0
NOTE_LIMIT = 200
ROUTES = ("plan_only", "plan_and_shop")
SHOP_OPINIONS = ("recommend_buy", "not_recommended")
REVIEWS = ("accept", "repick")


class AlternativeAgents(Protocol):
    """Supervisor, planning and shopping agents. Every method raises on failure."""

    def supervisor_route(
        self, context: dict[str, Any], routes: list[str], *, deadline: float
    ) -> dict[str, Any]:
        """{"route": "plan_only" | "plan_and_shop", "note": str}"""
        ...

    def plan_pick(
        self, context: dict[str, Any], menus: list[dict[str, Any]], *, deadline: float
    ) -> dict[str, Any]:
        """{"menu_ref": one of menus, "note": str}"""
        ...

    def shop_opinion(
        self, context: dict[str, Any], items: list[dict[str, Any]], *, deadline: float
    ) -> dict[str, Any]:
        """{"opinion": "recommend_buy" | "not_recommended", "note": str}"""
        ...

    def supervisor_review(
        self,
        context: dict[str, Any],
        picked: dict[str, Any],
        others: list[dict[str, Any]],
        *,
        deadline: float,
    ) -> dict[str, Any]:
        """{"decision": "accept" | "repick", "note": str}"""
        ...

    def supervisor_integrate(
        self,
        context: dict[str, Any],
        options: list[dict[str, Any]],
        opinions: list[dict[str, Any]],
        *,
        deadline: float,
    ) -> dict[str, Any]:
        """{"recommended": option_ref, "alternative": option_ref, "note": str}"""
        ...


class CoordinationFailed(Exception):
    """An agent answer was outside what the code offered."""


def menu_views(
    candidates: list[dict[str, Any]], vegetable: str | None = None
) -> list[dict[str, Any]]:
    """What the agents read per replacement; ``menu_ref`` is a per-call label."""
    return [
        {
            "menu_ref": f"menu_{index}",
            "name": candidate.get("name"),
            "main_food_group": candidate.get("main_food_group"),
            "is_new": bool(candidate.get("is_new")),
            "has_challenge_vegetable": has_challenge_vegetable(candidate, vegetable),
            "questions_before_cooking": len(candidate.get("pending_presence") or []),
        }
        for index, candidate in enumerate(candidates, start=1)
    ]


def _review_views(
    picked: dict[str, Any], others: list[dict[str, Any]], context: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute review facts from recorded groups and the Tool's question counts."""
    counts = context.get("week_food_group_counts") or {}
    most_eaten_count = max(counts.values(), default=0)
    lunch = context.get("today_lunch_food_groups") or []
    group = picked["main_food_group"]
    picked_count = counts.get(group, 0) if most_eaten_count > 0 and group else None
    picked_view = {
        **picked,
        "week_most_eaten": picked_count == most_eaten_count if picked_count is not None else None,
        "same_as_lunch": group in lunch if lunch and group else None,
    }
    alternative_views = [
        {
            **menu,
            "week_less_than_picked": (
                counts.get(menu["main_food_group"], 0) < picked_count
                if picked_count is not None and menu["main_food_group"]
                else None
            ),
            "questions_more_than_picked": (
                menu["questions_before_cooking"] - picked["questions_before_cooking"]
            ),
            # A repick for lunch overlap should not land on another lunch-group menu (#358 R6).
            "same_as_lunch": (
                menu["main_food_group"] in lunch if lunch and menu["main_food_group"] else None
            ),
        }
        for menu in others
    ]
    return picked_view, alternative_views


def shopping_items(rows: list[dict[str, Any]], names: dict[str, str]) -> list[dict[str, Any]]:
    """Tool-computed purchases with names instead of IDs."""
    return [
        {
            "name": names.get(row.get("ingredient_id"), "재료"),
            "unit": row.get("unit"),
            "need_min": row.get("need_min"),
            "need_max": row.get("need_max"),
        }
        for row in rows
    ]


def coordination_context(state: dict[str, Any]) -> dict[str, Any]:
    """Shared context: the original menu, what is missing and the balance guide."""
    presence = state.get("presence") or {}
    without = set(state.get("without_ingredient_ids") or [])
    missing = [
        item.get("name")
        for item in state.get("required_ingredients") or []
        if presence.get(item["ingredient_id"]) is False or item["ingredient_id"] in without
    ]
    guide = state.get("lunch_food_groups") or {}
    lunch = list(guide.get("lunch") or [])
    # MenuChoice counts today's lunch once for ranking. Keep it separate from A7's week.
    week = week_before_today(state.get("food_group_counts"), lunch)
    selected = state.get("selected_menu") or {}
    return {
        "original_menu": selected.get("name"),
        "original_menu_food_group": selected.get("main_food_group"),
        "missing_ingredients": missing,
        "today_lunch_food_groups": lunch,
        "week_food_group_counts": week,
        "challenge_vegetable": challenge_vegetable(state.get("conditions") or {}),
    }


def option_ids(alternatives: dict[str, Any]) -> list[str]:
    """``choose_alternative`` option IDs in R3 order (menus first, then shopping)."""
    ids = [f"menu:{c['menu_id']}" for c in alternatives.get("candidates") or []]
    if alternatives.get("shopping_ingredients"):
        ids.append(SHOP_OPTION_ID)
    return ids


def _note(answer: dict[str, Any]) -> str | None:
    note = answer.get("note")
    return note[:NOTE_LIMIT] if isinstance(note, str) else None


class _Run:
    """One coordination: budget, per-step messages and the call wrapper."""

    def __init__(self, clock: Callable[[], float], budget: float):
        self.clock = clock
        self.started = clock()
        self.budget = budget
        self.messages: list[dict[str, Any]] = []

    def deadline(self) -> float:
        left = self.budget - (self.clock() - self.started)
        if left < MIN_CALL_SECONDS:
            raise TimeoutError("A7 coordination budget used up")
        return min(PER_CALL_SECONDS, left)

    def call(self, agent: str, step: str, fn: Callable[[float], dict[str, Any]]) -> dict:
        deadline = self.deadline()
        started = self.clock()
        try:
            answer = fn(deadline)
            if not isinstance(answer, dict):
                raise CoordinationFailed("answer is not an object")
        except Exception as error:
            self.log(agent, step, None, None, "failed", started, error=type(error).__name__)
            raise
        return {"answer": answer, "started": started}

    def log(
        self,
        agent: str,
        step: str,
        choice: str | None,
        reason: str | None,
        source: str,
        started: float | None = None,
        **extra: Any,
    ) -> None:
        elapsed = 0 if started is None else round((self.clock() - started) * 1000)
        self.messages.append(
            agent_log.message(
                "A7", agent, step, choice, reason=reason, source=source, elapsed_ms=elapsed, **extra
            )
        )
        logger.info(
            "A7 agent=%s step=%s source=%s choice=%s elapsed_ms=%d",
            agent,
            step,
            source,
            choice,
            elapsed,
        )


def coordinate(
    agents: AlternativeAgents | None,
    alternatives: dict[str, Any],
    context: dict[str, Any],
    names: dict[str, str],
    *,
    clock: Callable[[], float] = perf_counter,
    budget: float = BUDGET_SECONDS,
) -> tuple[list[str] | None, list[dict[str, Any]]]:
    """Return (option IDs in the order to show, or None for the R3 order; messages)."""
    if agents is None:
        return None, []
    candidates = list(alternatives.get("candidates") or [])
    shopping = list(alternatives.get("shopping_ingredients") or [])
    ids = option_ids(alternatives)
    run = _Run(clock, budget)
    if len(ids) < 2:
        # Code decides this, not the supervisor: nothing to coordinate.
        run.log("code", "skip", None, "one option or fewer", "rule")
        return None, run.messages
    try:
        order = _coordinate(run, agents, candidates, shopping, context, names, ids)
    except Exception as error:  # noqa: BLE001 - every failure keeps the R3 order
        # The safety net is code: a failed agent cannot decide what happens next.
        run.log("code", "fallback", None, None, "rule_fallback", error=type(error).__name__)
        logger.warning("A7 coordination fallback error=%s", type(error).__name__)
        return None, run.messages
    return order, run.messages


def _coordinate(
    run: _Run,
    agents: AlternativeAgents,
    candidates: list[dict[str, Any]],
    shopping: list[dict[str, Any]],
    context: dict[str, Any],
    names: dict[str, str],
    ids: list[str],
) -> list[str]:
    menus = menu_views(candidates, context.get("challenge_vegetable"))
    by_ref = {menu["menu_ref"]: menu for menu in menus}
    ref_to_id = {menu["menu_ref"]: ids[i] for i, menu in enumerate(menus)}
    if shopping:
        ref_to_id[SHOP_REF] = SHOP_OPTION_ID
    items = shopping_items(shopping, names)

    # (1) Which agents to ask. Code decides when only one route is possible.
    if menus and shopping:
        got = run.call(
            "supervisor",
            "route",
            lambda d: agents.supervisor_route(context, list(ROUTES), deadline=d),
        )
        route = got["answer"].get("route")
        if route not in ROUTES:
            raise CoordinationFailed("route not offered")
        run.log("supervisor", "route", route, _note(got["answer"]), "ai", got["started"])
    else:
        route = "plan_only"
        run.log("supervisor", "route", route, "only replacement menus offered", "rule")

    # (2) planning and (3) shopping, in parallel when both are asked.
    plan, shop = _plan_and_shop(run, agents, context, menus, items, route)
    pick_ref = plan["menu_ref"] if plan is not None else None

    # (4) Accept the pick or ask once for another one from the same list.
    review_opinion = None
    others = [menu for menu in menus if menu["menu_ref"] != pick_ref]
    if pick_ref is not None and others:
        picked_view, alternative_views = _review_views(by_ref[pick_ref], others, context)
        got = run.call(
            "supervisor",
            "review",
            lambda d: agents.supervisor_review(context, picked_view, alternative_views, deadline=d),
        )
        decision = got["answer"].get("decision")
        if decision not in REVIEWS:
            raise CoordinationFailed("review decision not offered")
        review_note = _note(got["answer"])
        review_opinion = {
            "agent": "supervisor_review",
            "option_ref": pick_ref,
            "decision": decision,
            "note": review_note,
        }
        run.log("supervisor", "review", decision, review_note, "ai", got["started"])
        if decision == "repick":
            # The planner hears why it was sent back; the menus are still only the rest.
            feedback = {**context, "supervisor_feedback": review_note}
            got = run.call(
                "planner", "repick", lambda d: agents.plan_pick(feedback, others, deadline=d)
            )
            plan = got["answer"]
            ref = plan.get("menu_ref")
            if ref not in {menu["menu_ref"] for menu in others}:
                raise CoordinationFailed("repick outside the remaining menus")
            pick_ref = ref
            run.log("planner", "repick", by_ref[ref]["name"], _note(plan), "ai", got["started"])

    # (5) Merge the opinions into one recommendation and one alternative.
    options = [{"option_ref": menu["menu_ref"], "type": "menu", **menu} for menu in menus]
    if shopping:
        options.append({"option_ref": SHOP_REF, "type": "shopping", "items": items})
    for option in options:
        option.pop("menu_ref", None)
    opinions: list[dict[str, Any]] = []
    if plan is not None:
        opinions.append({"agent": "planner", "option_ref": pick_ref, "note": _note(plan)})
    if shop is not None:
        opinions.append(
            {
                "agent": "shopping",
                "option_ref": SHOP_REF,
                "opinion": shop["opinion"],
                "note": _note(shop),
            }
        )
    if review_opinion is not None:
        opinions.append(review_opinion)
    got = run.call(
        "supervisor",
        "integrate",
        lambda d: agents.supervisor_integrate(context, options, opinions, deadline=d),
    )
    recommended = got["answer"].get("recommended")
    alternative = got["answer"].get("alternative")
    if recommended not in ref_to_id or alternative not in ref_to_id or recommended == alternative:
        raise CoordinationFailed("recommendation not offered")

    def label(ref: str) -> str:
        return SHOP_LABEL if ref == SHOP_REF else str(by_ref[ref]["name"])

    run.log(
        "supervisor",
        "integrate",
        f"{label(recommended)} > {label(alternative)}",
        _note(got["answer"]),
        "ai",
        got["started"],
        recommended=recommended,
        alternative=alternative,
        same_as_rule=[ref_to_id[recommended], ref_to_id[alternative]] == ids[:2],
    )
    if recommended == SHOP_REF:
        # PM (#328, 2026-12-10): a replacement menu comes first by default. Shopping goes
        # first only when the parent said to keep the original menu, which A7 does not
        # ask yet. ``alternative`` is then a menu: only one shopping option exists.
        recommended, alternative = alternative, recommended
        run.log(
            "code",
            "menu_first",
            f"{label(recommended)} > {label(alternative)}",
            "대체 메뉴 먼저(PM 기본값)",
            "code",
        )

    # (6) Code only moves the two to the front; every option stays.
    front = [ref_to_id[recommended], ref_to_id[alternative]]
    return [*front, *(option_id for option_id in ids if option_id not in front)]


def _plan_and_shop(
    run: _Run,
    agents: AlternativeAgents,
    context: dict[str, Any],
    menus: list[dict[str, Any]],
    items: list[dict[str, Any]],
    route: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    by_ref = {menu["menu_ref"]: menu for menu in menus}
    ask_plan = len(menus) >= 2
    ask_shop = route == "plan_and_shop"
    deadline = run.deadline()
    jobs: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="oneeat-a7") as pool:
        started = run.clock()
        if ask_plan:
            jobs["plan"] = pool.submit(agents.plan_pick, context, menus, deadline=deadline)
        if ask_shop:
            jobs["shop"] = pool.submit(agents.shop_opinion, context, items, deadline=deadline)
        answers: dict[str, dict[str, Any]] = {}
        failure: Exception | None = None
        for name, future in jobs.items():
            try:
                answer = future.result()
                if not isinstance(answer, dict):
                    raise CoordinationFailed("answer is not an object")
                answers[name] = answer
            except Exception as error:  # noqa: BLE001 - logged, then the whole run falls back
                agent = "planner" if name == "plan" else "shopping"
                step = "pick" if name == "plan" else "opinion"
                run.log(agent, step, None, None, "failed", started, error=type(error).__name__)
                failure = failure or error
        if failure is not None:
            raise failure

    plan = answers.get("plan")
    if plan is not None:
        pick_ref = plan.get("menu_ref")
        if pick_ref not in by_ref:
            raise CoordinationFailed("pick outside the offered menus")
        run.log("planner", "pick", by_ref[pick_ref]["name"], _note(plan), "ai", started)
    elif menus:
        plan = {"menu_ref": menus[0]["menu_ref"]}
        run.log("planner", "pick", menus[0]["name"], "only one replacement menu", "rule")

    shop = answers.get("shop")
    if shop is not None:
        opinion = shop.get("opinion")
        if opinion not in SHOP_OPINIONS:
            raise CoordinationFailed("shopping opinion not offered")
        run.log("shopping", "opinion", opinion, _note(shop), "ai", started)
    return plan, shop
