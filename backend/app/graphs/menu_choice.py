"""Graph A, A1-A4: load context, rank menus and let the parent choose one.

Planning doc (2026-11-26) graph A: look up family conditions, school lunch,
favorite menus and weekly balance -> candidates that passed the pre-check ->
[interrupt] parent chooses a menu or "오늘은 요리 못 해요".

Who does what:
- R6 loads stored data (``load_menu_context``). School lunch rows are only the
  confirmed rows for the exact school, date and meal; a NEIS failure is not an
  error, the job continues with "급식 정보 없음" (status ``none``).
- R3 Tools build the lunch summary and rank reviewed menus. ``rank_menus``
  already removes menus that break allergy, exclusion or lunch-overlap rules.
- This module (R2) only decides the flow and when to wait for the parent.

R3 answer (2026-11-26, state.md section 6 A2~A4 note):
- A2-A3 call ``rank_menus`` once. ``rejected`` is the list of filtered menus,
  not a re-recommend trigger; the planning doc's "re-recommend up to 2 times" is
  covered by that filtering. No candidate -> ``held(no_candidate)``.
- One passing candidate is still offered with "요리 못 해요" (proposal, R5 to
  confirm against the planning doc's "2~3 candidates").
- ``manual_ingredients`` (pantry seasonings, items past the 6-photo limit) are
  asked with one tap in A5-A6 and go into ``presence``; A8 refuses missing ones.

Lunch food groups at A4 (#79 basic guide A, PM decision 2026-11-27):
- A4 shows "제공된 점심 메뉴 기준, 저녁에 더해 볼 식품군". Only the confirmed
  lunch from ``build_school_meal`` counts. No confirmed lunch (no data,
  conflicting rows, confirmed no meal) or no menu with a known group ->
  ``status: "none"`` and the screen shows general info only. This is a
  food-group guide, not a nutrient calculation or intake claim.
- Ranking (option 1, R2 2026-11-27, R3/R6 to confirm in #86): R6 sends
  ``food_group_counts`` for the 7 days up to yesterday (lunch + dinner meals per
  group, R3 ``weekly_balance``). A1 adds 1 for each group in today's confirmed
  lunch, so groups the child already got today rank later. Today is not in the
  R6 window, so nothing is counted twice. The counts only break ties in R3
  ``rank_menus``; filters, A8 and A9 never use them.

Graph A is assembled in ``graph_a.py``; this module only adds the A1-A4 nodes.
"""

from datetime import date
from typing import Any, Protocol

from langgraph.graph import StateGraph
from langgraph.types import interrupt

from app.graphs import agent_log
from app.graphs.state import CommonState

# Fields shown on the A4 screen. Photo targets stay in state for A5; the parent
# sees only what is needed to choose (R4 screen, proposal).
CHOICE_FIELDS = (
    "candidate_id",
    "name",
    "is_new",
    "child_tip",
    "main_food_group",
    "cooking_confirmed",
    "family_confirmed",
    "stock_summary",
)


def _candidate_history(previous: list[dict], candidates: list[dict]) -> list[dict]:
    fields = ("candidate_id", "menu_id", "version", "name", "is_new", "main_food_group")
    history = {}
    for candidate in [*previous, *candidates]:
        menu_id = candidate.get("menu_id") or candidate["candidate_id"]
        history.setdefault(menu_id, {key: candidate[key] for key in fields if key in candidate})
    return list(history.values())


def yesterday_of(state: dict[str, Any]) -> list[str]:
    """Yesterday's confirmed dinner menu IDs kept at A1 (#464); empty for older jobs."""
    return list(state.get("yesterday_menu_ids") or [])


def stock_tier(candidate: dict[str, Any]) -> int:
    """Use R3's request-local stock priority, or tier 0 for legacy candidates (#459)."""
    tier = candidate.get("stock_tier")
    return tier if type(tier) is int and tier >= 0 else 0


# Food groups used for the A4 guide (R3 school-menu rules, #80), in screen order.
FOOD_GROUPS = ("곡류", "단백질", "채소", "과일", "유제품")
# School-meal statuses that mean a confirmed lunch was found for this day.
# ``mapping_failed`` only means the menus are not in R3's lunch-overlap
# dictionary; their food groups may still be known (R3 #80 rules, #83 review).
# Same set as R3 ``weekly_balance``.
LUNCH_FOUND = frozenset({"ok", "cached", "partial", "mapping_failed"})


def lunch_food_groups(school_meal: dict[str, Any] | None) -> dict[str, Any]:
    """Groups in today's confirmed lunch and groups to add at dinner (A4 guide).

    ``partial``: some lunch menus have no known group, so ``to_add`` may list a
    group the lunch already had. ``estimated``: a group came from R3 name rules
    (``food_group_source: "rule"``, #80) and the screen may show it as "추정" (R4).
    """
    empty = {"status": "none", "lunch": [], "to_add": [], "partial": False, "estimated": False}
    meal = school_meal or {}
    if meal.get("status") not in LUNCH_FOUND:
        return empty
    seen: set[str] = set()
    partial = estimated = False
    for item in meal.get("items") or []:
        groups = [group for group in item.get("food_groups") or [] if group in FOOD_GROUPS]
        if not groups:
            partial = True
            continue
        seen.update(groups)
        estimated = estimated or item.get("food_group_source") == "rule"
    if not seen:
        return empty
    return {
        "status": "ok",
        "lunch": [group for group in FOOD_GROUPS if group in seen],
        "to_add": [group for group in FOOD_GROUPS if group not in seen],
        "partial": partial,
        "estimated": estimated,
    }


def merge_lunches(meals: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine each child's ``build_school_meal`` result into one lunch for A2-A4.

    Children may attend different institutions (one source per child). Dinner must
    not overlap any child's confirmed lunch, so the items of every found lunch are
    joined (same menu name once). One source keeps the tool result unchanged. Status
    follows ``build_school_meal``: every item mapped -> ok (cached only if all were
    cached), some -> partial, none -> mapping_failed. No found lunch -> none, with
    ``confirmed_no_meal`` only when every child had a confirmed day without a meal.
    A child without a source enters as a lunch without data (no ``reason``), so one
    child's "no meal" is never reported as the whole household's.
    """
    if len(meals) == 1:
        return meals[0]
    base: dict[str, Any] = {
        "source_id": None,
        "source_ids": [meal.get("source_id") for meal in meals],
        "date": meals[0].get("date") if meals else None,
        "meal": "lunch",
        "status": "none",
        "items": [],
    }
    found = [meal for meal in meals if meal.get("status") in LUNCH_FOUND]
    if not found:
        reasons = {meal.get("reason") for meal in meals}
        if meals and reasons == {"confirmed_no_meal"}:
            base["reason"] = "confirmed_no_meal"
        elif "conflicting_records" in reasons:
            base["reason"] = "conflicting_records"
        return base
    items: list[dict[str, Any]] = []
    names: set[Any] = set()
    for meal in found:
        for item in meal.get("items") or []:
            if item.get("menu") not in names:
                names.add(item.get("menu"))
                items.append(item)
    mapped = sum(item.get("main_category") is not None for item in items)
    if items and mapped == len(items):
        status = "cached" if all(meal["status"] == "cached" for meal in found) else "ok"
    else:
        status = "partial" if mapped else "mapping_failed"
    return {**base, "status": status, "items": items}


def with_today_lunch(counts: dict[str, int] | None, guide: dict[str, Any]) -> dict[str, int]:
    """R6 counts up to yesterday plus 1 per group in today's confirmed lunch (#86)."""
    merged = dict(counts or {})
    for group in guide["lunch"]:
        merged[group] = merged.get(group, 0) + 1
    return merged


class MenuChoiceTools(Protocol):
    def load_menu_context(self, household_id: str, meal_date: str) -> dict[str, Any]:
        """Stored data for this household and date (R6).

        {"conditions": {...}, "favorite_menu_ids": [...], "recent_menu_ids": [...],
         "food_group_counts": {...}, "school_source_id": str | None,
         "school_schedules": [...],  # confirmed lunch rows only
         "school_sources": [{"child_id", "source_id", "schedules"}]}  # every child,
         # source_id None when that child has no source yet

        ``school_sources`` is optional: without it the single ``school_source_id``
        and ``school_schedules`` are used (contexts made before per-child sources).

        ``food_group_counts``: meals per food group over the 7 days before
        ``meal_date`` (today excluded, option 1 in #86).

        ``yesterday_menu_ids`` (optional, #464): menu IDs of the dinner on the day
        before ``meal_date`` that a current child was confirmed to have eaten;
        unconfirmed meals are left out. Missing means none.
        """

    def suggest_next_challenge(
        self, conditions: dict, *, start_date: date, as_of: date, previous_vegetables: list[str]
    ) -> dict:
        """Evaluate the saved household choice against current conditions (R3)."""

    def build_school_meal(
        self,
        schedules: list[dict[str, Any]],
        *,
        source_id: str,
        meal_date: date,
        allergies: list[str],
    ) -> dict[str, Any]:
        """R3 ``build_school_meal``. ``status: "none"`` means no lunch info."""

    def rank_menus(
        self,
        conditions: dict[str, Any],
        *,
        favorite_menu_ids: list[str],
        recent_menu_ids: list[str],
        food_group_counts: dict[str, int],
        tried_menu_ids: list[str],
        stock: list[dict[str, Any]] | None = None,
        yesterday_menu_ids: list[str] = (),
        challenge_success: list[dict[str, Any]] | None = None,
        shown_menu_ids: list[str] = (),
    ) -> dict[str, Any]:
        """R3 ``R3MenuTools.rank_menus``: {"candidates": [...], "rejected": [...]}.

        ``stock`` (#351, optional): parent-confirmed ``[{ingredient_id, present}]``;
        P2 reorders the same passed candidates, nothing is added or removed.
        ``yesterday_menu_ids`` (#464, optional): yesterday's dinner only fills
        places the other candidates leave empty, whatever its stock.
        ``challenge_success`` (#309, optional): tasting rates of all consenting
        households; only the order of the same passed candidates changes."""

    def recheck_candidates(self, conditions: dict, candidates: list[dict], *, stock=None) -> dict:
        """Revalidate saved candidates against the current household conditions (R3)."""


class MenuChoiceState(CommonState, total=False):
    refresh_mode: str | None
    shown_menu_ids: list[str]
    shown_candidates: list[dict[str, Any]]
    initial_candidates: list[dict[str, Any]]
    refresh_exhausted: bool
    refresh_restored: bool
    include_sides: bool
    # #329·#351: how many recent stock rows reordered the candidates (None: not used).
    ranking_stock_count: int | None
    # Input: the dinner date as ISO text (kept as text so the checkpoint stays plain).
    meal_date: str
    conditions: dict[str, Any]
    challenge_status: dict[str, Any]
    favorite_menu_ids: list[str]
    recent_menu_ids: list[str]
    # #464: yesterday's confirmed dinner, passed to R3 so it only fills empty places.
    yesterday_menu_ids: list[str]
    # #309: all consenting households' tasting rates, read once so a resume reuses them.
    challenge_success: list[dict[str, Any]]
    # Ranking input: R6 counts up to yesterday plus today's confirmed lunch.
    food_group_counts: dict[str, int]
    # A4 guide from today's confirmed lunch (see ``lunch_food_groups``).
    lunch_food_groups: dict[str, Any]
    candidates: list[dict[str, Any]]
    # A3 planning agent log (#328, off by default). Never shown on screen.
    planner_decisions: list[dict[str, Any]]
    # Every agent, parent and code step of the job (``app.graphs.agent_log``, #328).
    agent_messages: list[dict[str, Any]]
    rejected_menus: list[dict[str, Any]]
    tried_menu_ids: list[str]
    # Output of A4: the chosen candidate as ranked (not as sent by the client).
    selected_menu: dict[str, Any] | None
    cannot_cook: bool


def dinner_conditions(ctx: dict, meal_date: str, tools: MenuChoiceTools) -> tuple[dict, dict]:
    """Resolve R6's household_challenge before ranking or final approval.

    Older context providers can still supply pre-resolved ranking conditions.
    A provider supplying household_challenge (even None) takes precedence.

    #125 "오늘은 도전 쉬기": R6 passes this job's parent choice as top-level
    ``preferences.skip_challenge_today``. This dinner runs without the vegetable
    (no taste question in graph B); the saved two-week setting is left untouched
    and not re-judged. Only ``True`` skips; anything else is the normal plan.
    """
    conditions = dict(ctx["conditions"])
    if (ctx.get("preferences") or {}).get("skip_challenge_today") is True:
        conditions.pop("challenge", None)
        conditions["preferences"] = {
            **(conditions.get("preferences") or {}),
            "skip_challenge_today": True,
        }
        return conditions, {"status": "skipped"}
    if "household_challenge" not in ctx and conditions.get("challenge"):
        return conditions, {}
    conditions.pop("challenge", None)
    saved = ctx.get("household_challenge") or {}
    if not saved.get("vegetable") or not saved.get("start_date"):
        return conditions, {"status": "no_current"}
    try:
        start = date.fromisoformat(saved["start_date"])
    except (ValueError, TypeError):
        return conditions, {"status": "invalid_start"}
    scoped = {**conditions, "challenge": {"vegetable": saved["vegetable"]}}
    result = tools.suggest_next_challenge(
        scoped,
        start_date=start,
        as_of=date.fromisoformat(meal_date),
        previous_vegetables=saved.get("previous_vegetables") or [],
    )
    return (scoped if result["status"] == "keep" else conditions), result


def add_menu_choice_nodes(
    builder: StateGraph,
    tools: MenuChoiceTools,
    *,
    exit_cook: str,
    exit_cannot_cook: str,
    exit_hold: str,
) -> None:
    """Add A1-A4 to ``builder``. Enter at ``load_menu_context``."""

    def load_menu_context(state: MenuChoiceState) -> dict:
        ctx = tools.load_menu_context(state["household_id"], state["meal_date"])
        conditions, challenge_status = dinner_conditions(ctx, state["meal_date"], tools)
        sources = ctx.get("school_sources")
        if sources is None:
            source_id = ctx.get("school_source_id")
            sources = (
                [{"source_id": source_id, "schedules": ctx.get("school_schedules") or []}]
                if source_id
                else []
            )
        # Siblings at the same institution share one lunch.
        unique = list({s["source_id"]: s for s in sources if s.get("source_id")}.values())
        if unique:
            meals = [
                tools.build_school_meal(
                    source.get("schedules") or [],
                    source_id=source["source_id"],
                    meal_date=date.fromisoformat(state["meal_date"]),
                    allergies=list(conditions.get("allergies") or []),
                )
                for source in unique
            ]
            if any(not s.get("source_id") for s in sources):
                # A child without a source: their lunch is unknown, not "no meal".
                meals.append(
                    {
                        "source_id": None,
                        "date": state["meal_date"],
                        "meal": "lunch",
                        "status": "none",
                        "items": [],
                    }
                )
            conditions["school_meal"] = merge_lunches(meals)
        else:
            # No school or kindergarten registered: same as "급식 정보 없음".
            conditions["school_meal"] = {"status": "none", "items": []}
        guide = lunch_food_groups(conditions["school_meal"])
        # #309: only an ordering hint, so any failure here ranks as without it.
        load_success = getattr(tools, "load_challenge_success", None)
        try:
            success = list(load_success() or []) if load_success is not None else []
        except Exception:  # noqa: BLE001
            success = []
        return {
            "stage": "load_menu_context",
            "challenge_success": success,
            "challenge_status": challenge_status,
            "conditions": conditions,
            "favorite_menu_ids": list(ctx.get("favorite_menu_ids") or []),
            "recent_menu_ids": list(ctx.get("recent_menu_ids") or []),
            "yesterday_menu_ids": [
                str(menu_id) for menu_id in ctx.get("yesterday_menu_ids") or [] if menu_id
            ],
            "food_group_counts": with_today_lunch(ctx.get("food_group_counts"), guide),
            "lunch_food_groups": guide,
            "tried_menu_ids": [],
            "hold_reason": None,
        }

    def propose_candidates(state: MenuChoiceState) -> dict:
        mode = state.get("refresh_mode")
        # Registered stock (#329, ONEEAT_STOCK_RANKING, default off): still one
        # rank_menus call; stock only reorders the candidates that passed the filters.
        # Stock is only an ordering hint: any failure here ranks as without stock.
        load_stock = getattr(tools, "load_ranking_stock", None)
        try:
            stock = load_stock() if load_stock is not None else None
        except Exception:  # noqa: BLE001
            stock = None
        if mode == "restore":
            restored = tools.recheck_candidates(
                state["conditions"], state["initial_candidates"], stock=stock
            )["candidates"]
            if not restored:
                # The first list may have become invalid while an earlier page is still eligible.
                history = state.get("shown_candidates") or state.get("candidates") or []
                restored = tools.recheck_candidates(state["conditions"], history, stock=stock)[
                    "candidates"
                ][:3]
            return {
                "stage": "propose_candidates",
                "refresh_mode": None,
                "refresh_restored": True,
                "candidates": restored,
                # A fresh ranking, not a saved-version recheck, decides that no candidates exist.
                "hold_reason": None,
            }
        ranked = tools.rank_menus(
            state["conditions"],
            favorite_menu_ids=state["favorite_menu_ids"],
            recent_menu_ids=state["recent_menu_ids"],
            food_group_counts=state["food_group_counts"],
            tried_menu_ids=state.get("tried_menu_ids", []),
            **({"shown_menu_ids": state["shown_menu_ids"]} if mode == "next" else {}),
            **({"stock": stock} if stock else {}),
            **(
                {"challenge_success": success}
                if (success := state.get("challenge_success"))
                else {}
            ),
            # #464: only when there is one, like ``stock``: jobs from before this field
            # and Tools without the argument keep the old call.
            **({"yesterday_menu_ids": yesterday} if (yesterday := yesterday_of(state)) else {}),
        )
        candidates = ranked["candidates"]
        update: dict = {
            "stage": "propose_candidates",
            "ranking_stock_count": len(stock) if stock else None,
            "refresh_mode": None,
        }
        if mode == "next" and ranked.get("exhausted"):
            current = tools.recheck_candidates(
                state["conditions"], state["candidates"], stock=stock
            )
            # exhausted means some eligible menus were already shown. A stale last page must
            # not prevent the parent from restoring the first list.
            update.update(
                candidates=current["candidates"], refresh_exhausted=True, hold_reason=None
            )
            return update
        planner = getattr(tools, "menu_planner", None)
        entry = None
        if planner is not None and candidates:
            from app.graphs import menu_planner

            # A3 planning agent (#328): reorders R3's passed list only, R3 order on failure.
            context = menu_planner.planner_context(state["conditions"], state)
            candidates, entry = menu_planner.plan_order(planner, candidates, context)
            if entry is not None:
                update["planner_decisions"] = [*(state.get("planner_decisions") or []), entry]
        # #464: yesterday's dinner only fills empty places, so it stays behind every
        # other menu, family-confirmed or not. #386: then family-confirmed menus first.
        # #459: then R3's stock tier, whether or not A3 ran. A stable sort keeps R3's
        # (or the AI's) order within ties.
        ate_yesterday = set(yesterday_of(state))
        candidates = sorted(
            candidates,
            key=lambda c: (
                c.get("menu_id") in ate_yesterday,
                not c.get("family_confirmed"),
                stock_tier(c),
            ),
        )
        update["agent_messages"] = agent_log.appended(
            state, *agent_log.a3_messages(candidates, entry)
        )
        update["candidates"] = candidates
        if mode != "next":
            update["initial_candidates"] = candidates
            update["refresh_exhausted"] = False
            update["refresh_restored"] = False
        previously_shown = state.get("shown_menu_ids", []) if mode == "next" else []
        update["shown_candidates"] = _candidate_history(
            state.get("shown_candidates", []) if mode == "next" else [], candidates
        )
        update["shown_menu_ids"] = list(
            dict.fromkeys(
                [
                    *previously_shown,
                    *(c.get("menu_id") or c["candidate_id"] for c in candidates),
                ]
            )
        )
        update["rejected_menus"] = ranked.get("rejected", [])
        # R2/R3: one call only. The R3 candidate list is deterministic for the same
        # input; with the planning AI on, only the order shown may differ. No
        # candidate ends the job here.
        if not ranked["candidates"]:
            update["hold_reason"] = "no_candidate"
        return update

    def choose_menu(state: MenuChoiceState) -> dict:
        candidates = state["candidates"]
        answer = interrupt(
            {
                "kind": "choose_menu",
                **(
                    {"challenge_status": state["challenge_status"]}
                    if state.get("challenge_status")
                    else {}
                ),
                "options": [
                    {
                        key: c.get(key)
                        for key in CHOICE_FIELDS
                        if key != "stock_summary" or isinstance(c.get(key), dict)
                    }
                    for c in candidates
                ],
                "cannot_cook_option": True,
                **({"refresh_exhausted": True} if state.get("refresh_exhausted") else {}),
                **({"refresh_restored": True} if state.get("refresh_restored") else {}),
                **(
                    {"side_selection": True}
                    if getattr(tools, "can_offer_sides", lambda: False)()
                    else {}
                ),
                # Jobs that reached A4 before this field existed resume without it.
                "lunch_food_groups": state.get("lunch_food_groups") or lunch_food_groups(None),
                # #429: no lunch menu could be compared, so the screen must say so.
                **(
                    {"lunch_overlap_unchecked": True}
                    if (state["conditions"].get("school_meal") or {}).get("status")
                    == "mapping_failed"
                    else {}
                ),
            }
        )
        if mode := answer.get("refresh"):
            # Older jobs may already be waiting before shown-menu history was added.
            seen = list(
                dict.fromkeys(
                    [
                        *(state.get("shown_menu_ids") or []),
                        *(c.get("menu_id") or c["candidate_id"] for c in candidates),
                    ]
                )
            )
            return {
                "stage": "choose_menu",
                "refresh_mode": mode,
                "shown_menu_ids": seen if mode != "stock" else [],
                "shown_candidates": _candidate_history(
                    state.get("shown_candidates", []), candidates
                )
                if mode != "stock"
                else [],
                "initial_candidates": state.get("initial_candidates") or candidates,
            }
        if answer.get("cannot_cook") is True:
            return {
                "stage": "choose_menu",
                "cannot_cook": True,
                "selected_menu": None,
                "agent_messages": agent_log.appended(
                    state,
                    agent_log.message("A4", "parent", "choose", "cannot_cook", source="parent"),
                ),
            }
        # The runner already rejected ids that were not offered.
        chosen = next(c for c in candidates if c["candidate_id"] == answer["candidate_id"])
        return {
            "stage": "choose_menu",
            "cannot_cook": False,
            "selected_menu": chosen,
            "include_sides": answer.get("include_sides") is True,
            "agent_messages": agent_log.appended(
                state,
                agent_log.message("A4", "parent", "choose", chosen.get("name"), source="parent"),
            ),
        }

    def route_after_propose(state: MenuChoiceState) -> str:
        return exit_hold if state.get("hold_reason") else "choose_menu"

    def route_after_choice(state: MenuChoiceState) -> str:
        if state.get("refresh_mode"):
            return "load_menu_context"
        return exit_cannot_cook if state.get("cannot_cook") else exit_cook

    builder.add_node("load_menu_context", load_menu_context)
    builder.add_node("propose_candidates", propose_candidates)
    builder.add_node("choose_menu", choose_menu)
    builder.add_edge("load_menu_context", "propose_candidates")
    builder.add_conditional_edges(
        "propose_candidates", route_after_propose, ["choose_menu", exit_hold]
    )
    builder.add_conditional_edges(
        "choose_menu", route_after_choice, [exit_cook, exit_cannot_cook, "load_menu_context"]
    )
