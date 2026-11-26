"""Graph A (planning doc 2026-11-26): A1-A7 joined into one graph.

A1-A4 (``menu_choice``) -> ``prepare_fridge_check`` -> A5-A6 (``fridge_check``)
-> ``route_after_fridge``, which picks the next step by state.md section 6,
looking only at the current menu's ingredients:
- every required ingredient ``present: true`` -> A8 recheck
- any ``present: false`` or ``without`` -> A7 alternatives
- unsettled ingredients left after the budget -> A7 with
  ``confirmation_budget_exhausted`` (only confirmed-present menus, else no_safe_menu)

A7 (R3 ``suggest_alternatives``) offers verified replacement menus and, when
possible, buying the original menu's missing ingredients. The parent chooses
(``choose_alternative``):
- a replacement menu -> only its unsettled ingredients are asked, without a new
  photo (``fridge_entry: "confirm"``), then ``route_after_fridge`` again
- shopping -> A8 with the missing ingredients left ``present: false``
- decline (``option_id: null``) -> ``held(alternative_declined)``
R3 returns ``no_safe_menu`` when nothing is left -> ``held(no_safe_menu)``.

Why the loop ends: the re-check after A7 is a final question, so the next A7
runs with ``confirmation_budget_exhausted`` and R3 offers only menus made from
ingredients already confirmed present (nothing left to ask). Every chosen menu
is also added to ``tried_menu_ids`` and never offered again.

Draft: A4a and A8-A9 are not built yet. Those paths stop with
``held(next_step_not_built)`` and carry the hand-off data, so nothing here
reports ``approved``. ``approved`` comes only from the A9 parent approval.
"""

from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs.fridge_check import (
    FridgeCheckState,
    FridgeCheckTools,
    add_fridge_check_nodes,
    to_r3_presence,
)
from app.graphs.menu_choice import MenuChoiceState, MenuChoiceTools, add_menu_choice_nodes

# Draft-only hold reason; removed when A4a and A8-A9 are wired in.
NOT_BUILT = "next_step_not_built"
SHOP_OPTION_ID = "shop"
# Fields of a replacement menu shown on the A7 screen (R4, proposal).
ALTERNATIVE_FIELDS = ("menu_id", "name", "is_new", "child_tip", "main_food_group")


class AlternativeTools(Protocol):
    def suggest_alternatives(
        self,
        menu_id: str,
        version: int,
        conditions: dict[str, Any],
        presence: list[dict[str, Any]],
        *,
        excluded_ingredient_ids: list[str],
        without_ingredient_ids: list[str],
        recent_menu_ids: list[str],
        tried_menu_ids: list[str],
        confirmation_budget_exhausted: bool,
    ) -> dict[str, Any]:
        """R3 ``R3MenuTools.suggest_alternatives``.

        {"candidates": [...ranked menus with "pending_presence"],
         "shopping_ingredients": [{"ingredient_id", "unit", "need_min", "need_max"}],
         "basis_servings": {...}, "held_reason": "no_safe_menu" | None}
        """


class GraphATools(MenuChoiceTools, FridgeCheckTools, AlternativeTools, Protocol):
    """R6 lookups, R3 ranking/lunch/alternative Tools and R1/R6 fridge Vision."""


class GraphAState(MenuChoiceState, FridgeCheckState, total=False):
    # Start input from the API request (``meal_date`` is in MenuChoiceState).
    # Declared so LangGraph keeps them; used only for the adult portion (A8).
    adult_lunch: str | None
    adult_goal: str | None
    next_step: str | None
    # A8 "exclude" answers (none until A8 exists); passed to R3 as excluded IDs.
    excluded_ingredient_ids: list[str]
    alternatives: dict[str, Any] | None
    shopping_chosen: bool


def required_ids(state: GraphAState) -> list[str]:
    return [item["ingredient_id"] for item in state.get("required_ingredients") or []]


def unresolved_ingredient_ids(state: GraphAState) -> list[str]:
    """Required ingredients still None and not ``without`` (A8 needs this empty)."""
    presence = state.get("presence") or {}
    without = set(state.get("without_ingredient_ids") or [])
    return [iid for iid in required_ids(state) if presence.get(iid) is None and iid not in without]


def to_r3_presence_rows(state: GraphAState) -> list[dict[str, Any]]:
    """Presence in the list form R3 Tools take: one row per checked ingredient."""
    presence = state.get("presence") or {}
    reasons = state.get("presence_reason") or {}
    return [
        {"ingredient_id": iid, "present": value, "presence_reason": reasons.get(iid)}
        for iid, value in presence.items()
    ]


def _required_from(menu: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """(required ingredients, manual IDs) from a ranked menu: photo + manual items."""
    required: dict[str, dict[str, Any]] = {}
    for row in [*menu.get("photo_targets", []), *menu.get("manual_ingredients", [])]:
        item = {"ingredient_id": row["ingredient_id"], "name": row["name"]}
        if "pantry" in row:
            # R3 (#53): basic seasoning; only these share the "모두 있어요" tap.
            item["pantry"] = row["pantry"]
        required.setdefault(row["ingredient_id"], item)
    manual = [row["ingredient_id"] for row in menu.get("manual_ingredients", [])]
    return list(required.values()), manual


def build_graph_a(tools: GraphATools, checkpointer):
    # Every normal path waits for a person, and resume needs a checkpoint.
    if checkpointer is None:
        raise ValueError("graph A requires a checkpointer")

    def prepare_fridge_check(state: GraphAState) -> dict:
        required, manual = _required_from(state["selected_menu"])
        return {
            "stage": "prepare_fridge_check",
            "required_ingredients": required,
            "manual_ingredient_ids": manual,
            "fridge_entry": "photo",
            "presence": {},
            "presence_reason": {},
            "without_ingredient_ids": [],
            "ingredient_checks": [],
            "excluded_ingredient_ids": [],
            "fridge_rounds": 0,
            "final_confirm_used": False,
            "shopping_chosen": False,
        }

    def route_after_fridge(state: GraphAState) -> dict:
        # Only the current menu counts: answers for an earlier menu stay in
        # ``presence`` for R3 but must not send this menu back to A7.
        presence = state.get("presence") or {}
        current = set(required_ids(state))
        missing = [iid for iid in current if presence.get(iid) is False]
        without = current & set(state.get("without_ingredient_ids") or [])
        if unresolved_ingredient_ids(state) or missing or without:
            next_step = "A7"
        else:
            next_step = "A8"
        return {"stage": "route_after_fridge", "next_step": next_step}

    def suggest_alternatives(state: GraphAState) -> dict:
        menu = state["selected_menu"]
        budget_used = bool(state.get("final_confirm_used")) or bool(
            unresolved_ingredient_ids(state)
        )
        result = tools.suggest_alternatives(
            menu["menu_id"],
            menu["version"],
            state["conditions"],
            to_r3_presence_rows(state),
            excluded_ingredient_ids=list(state.get("excluded_ingredient_ids") or []),
            without_ingredient_ids=list(state.get("without_ingredient_ids") or []),
            recent_menu_ids=list(state.get("recent_menu_ids") or []),
            tried_menu_ids=list(state.get("tried_menu_ids") or []),
            confirmation_budget_exhausted=budget_used,
        )
        update: dict = {"stage": "suggest_alternatives", "alternatives": result}
        if result.get("held_reason") == "no_safe_menu":
            update["hold_reason"] = "no_safe_menu"
        return update

    def choose_alternative(state: GraphAState) -> dict:
        result = state["alternatives"]
        options = [
            {
                "id": f"menu:{c['menu_id']}",
                "type": "menu",
                **{key: c.get(key) for key in ALTERNATIVE_FIELDS},
                "ask_count": len(c.get("pending_presence") or []),
            }
            for c in result.get("candidates") or []
        ]
        if result.get("shopping_ingredients"):
            options.append(
                {
                    "id": SHOP_OPTION_ID,
                    "type": "shopping",
                    "items": list(result["shopping_ingredients"]),
                }
            )
        answer = interrupt({"kind": "choose_alternative", "options": options})
        option_id = answer["option_id"]  # the runner allows only offered ids or null
        if option_id is None:
            return {"stage": "choose_alternative", "hold_reason": "alternative_declined"}
        if option_id == SHOP_OPTION_ID:
            # Missing ingredients stay false; A8 computes what to buy.
            return {"stage": "choose_alternative", "shopping_chosen": True, "next_step": "A8"}
        menu_id = option_id.removeprefix("menu:")
        chosen = next(c for c in result["candidates"] if c["menu_id"] == menu_id)
        required, manual = _required_from(chosen)
        tried = [*(state.get("tried_menu_ids") or []), state["selected_menu"]["menu_id"]]
        return {
            "stage": "choose_alternative",
            "selected_menu": chosen,
            "tried_menu_ids": tried,
            "required_ingredients": required,
            "manual_ingredient_ids": manual,
            # Re-check without a photo; earlier answers in ``presence`` are reused.
            "fridge_entry": "confirm",
        }

    def route_after_alternative(state: GraphAState) -> str:
        if state.get("hold_reason"):
            return "hold"
        if state.get("shopping_chosen"):
            return "not_built"
        return "fridge_start"

    def route_after_route(state: GraphAState) -> str:
        return "suggest_alternatives" if state["next_step"] == "A7" else "not_built"

    def not_built(state: GraphAState) -> dict:
        # Draft stop: hand-off data for the next step, never "approved".
        result: dict[str, Any] = {
            "status": "held",
            "reason": NOT_BUILT,
            "next_step": state.get("next_step") or "A4a",
        }
        if state.get("selected_menu"):
            menu = state["selected_menu"]
            result["selected_menu"] = {"menu_id": menu["menu_id"], "version": menu["version"]}
            result.update(to_r3_presence(state))
            result["unresolved_ingredient_ids"] = unresolved_ingredient_ids(state)
            result["ingredient_checks"] = list(state.get("ingredient_checks") or [])
            result["shopping_chosen"] = bool(state.get("shopping_chosen"))
            result["tried_menu_ids"] = list(state.get("tried_menu_ids") or [])
        return {"stage": "not_built", "result": result}

    def cannot_cook(state: GraphAState) -> dict:
        return {"stage": "cannot_cook", "next_step": "A4a"}

    def hold(state: GraphAState) -> dict:
        reason = state["hold_reason"]
        details: dict[str, Any] | None = None
        if reason == "no_candidate":
            rejected = state.get("rejected_menus") or []
            codes = sorted({issue["code"] for r in rejected for issue in r.get("issues", [])})
            details = {"rejected_codes": codes}
        elif reason in ("no_safe_menu", "alternative_declined"):
            details = {
                "selected_menu_id": state["selected_menu"]["menu_id"],
                "tried_menu_ids": list(state.get("tried_menu_ids") or []),
                **to_r3_presence(state),
            }
        return {
            "stage": "hold",
            "result": {"status": "held", "reason": reason, "details": details},
        }

    builder = StateGraph(GraphAState)
    add_menu_choice_nodes(
        builder,
        tools,
        exit_cook="prepare_fridge_check",
        exit_cannot_cook="cannot_cook",
        exit_hold="hold",
    )
    builder.add_node("prepare_fridge_check", prepare_fridge_check)
    add_fridge_check_nodes(builder, tools, exit_to="route_after_fridge")
    builder.add_node("route_after_fridge", route_after_fridge)
    builder.add_node("suggest_alternatives", suggest_alternatives)
    builder.add_node("choose_alternative", choose_alternative)
    builder.add_node("cannot_cook", cannot_cook)
    builder.add_node("not_built", not_built)
    builder.add_node("hold", hold)

    builder.add_edge(START, "load_menu_context")
    builder.add_edge("prepare_fridge_check", "fridge_start")
    builder.add_conditional_edges(
        "route_after_fridge", route_after_route, ["suggest_alternatives", "not_built"]
    )
    builder.add_conditional_edges(
        "suggest_alternatives",
        lambda state: "hold" if state.get("hold_reason") else "choose_alternative",
        ["choose_alternative", "hold"],
    )
    builder.add_conditional_edges(
        "choose_alternative", route_after_alternative, ["fridge_start", "not_built", "hold"]
    )
    builder.add_edge("cannot_cook", "not_built")
    builder.add_edge("not_built", END)
    builder.add_edge("hold", END)
    return builder.compile(checkpointer=checkpointer)
