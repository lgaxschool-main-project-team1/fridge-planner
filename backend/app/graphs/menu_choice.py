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

Draft: the A4a substitute product is not built yet, so ``cannot_cook`` just
leaves through ``exit_cannot_cook``.
"""

from datetime import date
from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs.state import CommonState

# Fields shown on the A4 screen. Photo targets stay in state for A5; the parent
# sees only what is needed to choose (R4 screen, proposal).
CHOICE_FIELDS = ("candidate_id", "name", "is_new", "child_tip", "main_food_group")


class MenuChoiceTools(Protocol):
    def load_menu_context(self, household_id: str, meal_date: str) -> dict[str, Any]:
        """Stored data for this household and date (R6).

        {"conditions": {...}, "favorite_menu_ids": [...], "recent_menu_ids": [...],
         "food_group_counts": {...}, "school_source_id": str | None,
         "school_schedules": [...]}  # confirmed lunch rows only
        """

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
    ) -> dict[str, Any]:
        """R3 ``R3MenuTools.rank_menus``: {"candidates": [...], "rejected": [...]}."""


class MenuChoiceState(CommonState, total=False):
    # Input: the dinner date as ISO text (kept as text so the checkpoint stays plain).
    meal_date: str
    conditions: dict[str, Any]
    favorite_menu_ids: list[str]
    recent_menu_ids: list[str]
    food_group_counts: dict[str, int]
    candidates: list[dict[str, Any]]
    rejected_menus: list[dict[str, Any]]
    tried_menu_ids: list[str]
    # Output of A4: the chosen candidate as ranked (not as sent by the client).
    selected_menu: dict[str, Any] | None
    cannot_cook: bool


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
        conditions = dict(ctx["conditions"])
        source_id = ctx.get("school_source_id")
        if source_id:
            conditions["school_meal"] = tools.build_school_meal(
                ctx.get("school_schedules") or [],
                source_id=source_id,
                meal_date=date.fromisoformat(state["meal_date"]),
                allergies=list(conditions.get("allergies") or []),
            )
        else:
            # No school or kindergarten registered: same as "급식 정보 없음".
            conditions["school_meal"] = {"status": "none", "items": []}
        return {
            "stage": "load_menu_context",
            "conditions": conditions,
            "favorite_menu_ids": list(ctx.get("favorite_menu_ids") or []),
            "recent_menu_ids": list(ctx.get("recent_menu_ids") or []),
            "food_group_counts": dict(ctx.get("food_group_counts") or {}),
            "tried_menu_ids": [],
            "hold_reason": None,
        }

    def propose_candidates(state: MenuChoiceState) -> dict:
        ranked = tools.rank_menus(
            state["conditions"],
            favorite_menu_ids=state["favorite_menu_ids"],
            recent_menu_ids=state["recent_menu_ids"],
            food_group_counts=state["food_group_counts"],
            tried_menu_ids=state.get("tried_menu_ids", []),
        )
        update: dict = {
            "stage": "propose_candidates",
            "candidates": ranked["candidates"],
            "rejected_menus": ranked.get("rejected", []),
        }
        # R2/R3: one call only. Ranking is deterministic, so asking again with the
        # same input returns the same list; no candidate ends the job here.
        if not ranked["candidates"]:
            update["hold_reason"] = "no_candidate"
        return update

    def choose_menu(state: MenuChoiceState) -> dict:
        candidates = state["candidates"]
        answer = interrupt(
            {
                "kind": "choose_menu",
                "options": [{key: c.get(key) for key in CHOICE_FIELDS} for c in candidates],
                "cannot_cook_option": True,
            }
        )
        if answer.get("cannot_cook") is True:
            return {"stage": "choose_menu", "cannot_cook": True, "selected_menu": None}
        # The runner already rejected ids that were not offered.
        chosen = next(c for c in candidates if c["candidate_id"] == answer["candidate_id"])
        return {"stage": "choose_menu", "cannot_cook": False, "selected_menu": chosen}

    def route_after_propose(state: MenuChoiceState) -> str:
        return exit_hold if state.get("hold_reason") else "choose_menu"

    def route_after_choice(state: MenuChoiceState) -> str:
        return exit_cannot_cook if state.get("cannot_cook") else exit_cook

    builder.add_node("load_menu_context", load_menu_context)
    builder.add_node("propose_candidates", propose_candidates)
    builder.add_node("choose_menu", choose_menu)
    builder.add_edge("load_menu_context", "propose_candidates")
    builder.add_conditional_edges(
        "propose_candidates", route_after_propose, ["choose_menu", exit_hold]
    )
    builder.add_conditional_edges("choose_menu", route_after_choice, [exit_cook, exit_cannot_cook])


def build_menu_choice_graph(tools: MenuChoiceTools, checkpointer):
    """Run A1-A4 on its own until A5-A9 are joined; the result is the hand-off."""
    if checkpointer is None:
        raise ValueError("menu choice graph requires a checkpointer")

    def menu_chosen(state: MenuChoiceState) -> dict:
        menu = state["selected_menu"]
        result = {
            "status": "approved",
            "selected_menu": {
                key: menu[key]
                for key in ("menu_id", "version", "photo_targets", "manual_ingredients")
            },
        }
        return {"stage": "menu_chosen", "result": result}

    def cannot_cook(state: MenuChoiceState) -> dict:
        # Draft: A4a (verified substitute product) is not built yet.
        return {"stage": "cannot_cook", "result": {"status": "substitute", "accepted": None}}

    def hold(state: MenuChoiceState) -> dict:
        rejected = state.get("rejected_menus") or []
        codes = sorted({issue["code"] for r in rejected for issue in r.get("issues", [])})
        return {
            "stage": "hold",
            "result": {
                "status": "held",
                "reason": state["hold_reason"],
                "details": {"rejected_codes": codes},
            },
        }

    builder = StateGraph(MenuChoiceState)
    add_menu_choice_nodes(
        builder,
        tools,
        exit_cook="menu_chosen",
        exit_cannot_cook="cannot_cook",
        exit_hold="hold",
    )
    builder.add_node("menu_chosen", menu_chosen)
    builder.add_node("cannot_cook", cannot_cook)
    builder.add_node("hold", hold)
    builder.add_edge(START, "load_menu_context")
    for name in ("menu_chosen", "cannot_cook", "hold"):
        builder.add_edge(name, END)
    return builder.compile(checkpointer=checkpointer)
