"""Graph A (planning doc 2026-11-26): A1-A6 joined into one graph.

A1-A4 (``menu_choice``) -> ``prepare_fridge_check`` -> A5-A6 (``fridge_check``)
-> ``route_after_fridge``, which picks the next step by state.md section 6:
- every required ingredient ``present: true`` -> A8 recheck
- any ``present: false`` or ``without`` -> A7 alternatives
- unsettled ingredients left after the budget -> A7 with
  ``confirmation_budget_exhausted`` (only confirmed-present menus, else no_safe_menu)

Draft: A4a and A7-A9 are not built yet. Those paths stop with
``held(next_step_not_built)`` and carry the hand-off data, so nothing here
reports ``approved``. ``approved`` comes only from the A9 parent approval.
"""

from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph

from app.graphs.fridge_check import (
    FridgeCheckState,
    FridgeCheckTools,
    add_fridge_check_nodes,
    to_r3_presence,
)
from app.graphs.menu_choice import MenuChoiceState, MenuChoiceTools, add_menu_choice_nodes

# Draft-only hold reason; removed when A4a and A7-A9 are wired in.
NOT_BUILT = "next_step_not_built"


class GraphATools(MenuChoiceTools, FridgeCheckTools, Protocol):
    """R6 lookups, R3 ranking/lunch Tools and R1/R6 fridge Vision."""


class GraphAState(MenuChoiceState, FridgeCheckState, total=False):
    next_step: str | None


def unresolved_ingredient_ids(state: GraphAState) -> list[str]:
    """Required ingredients still None and not ``without`` (A8 needs this empty)."""
    presence = state.get("presence") or {}
    without = set(state.get("without_ingredient_ids") or [])
    return [
        item["ingredient_id"]
        for item in state.get("required_ingredients") or []
        if presence.get(item["ingredient_id"]) is None and item["ingredient_id"] not in without
    ]


def build_graph_a(tools: GraphATools, checkpointer):
    # Every normal path waits for a person, and resume needs a checkpoint.
    if checkpointer is None:
        raise ValueError("graph A requires a checkpointer")

    def prepare_fridge_check(state: GraphAState) -> dict:
        menu = state["selected_menu"]
        required: dict[str, dict[str, Any]] = {}
        for row in [*menu.get("photo_targets", []), *menu.get("manual_ingredients", [])]:
            item = {"ingredient_id": row["ingredient_id"], "name": row["name"]}
            if "pantry" in row:
                # R3 (#53): basic seasoning; only these share the "모두 있어요" tap.
                item["pantry"] = row["pantry"]
            required.setdefault(row["ingredient_id"], item)
        return {
            "stage": "prepare_fridge_check",
            "required_ingredients": list(required.values()),
            "manual_ingredient_ids": [
                row["ingredient_id"] for row in menu.get("manual_ingredients", [])
            ],
            "fridge_entry": "photo",
            "presence": {},
            "presence_reason": {},
            "without_ingredient_ids": [],
            "ingredient_checks": [],
            "fridge_rounds": 0,
            "final_confirm_used": False,
        }

    def route_after_fridge(state: GraphAState) -> dict:
        presence = state.get("presence") or {}
        missing = [iid for iid, value in presence.items() if value is False]
        if unresolved_ingredient_ids(state) or missing or state.get("without_ingredient_ids"):
            next_step = "A7"
        else:
            next_step = "A8"
        return {"stage": "route_after_fridge", "next_step": next_step}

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
        return {"stage": "not_built", "result": result}

    def cannot_cook(state: GraphAState) -> dict:
        return {"stage": "cannot_cook", "next_step": "A4a"}

    def hold(state: GraphAState) -> dict:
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
    builder.add_node("cannot_cook", cannot_cook)
    builder.add_node("not_built", not_built)
    builder.add_node("hold", hold)

    builder.add_edge(START, "load_menu_context")
    builder.add_edge("prepare_fridge_check", "fridge_start")
    builder.add_edge("route_after_fridge", "not_built")
    builder.add_edge("cannot_cook", "not_built")
    builder.add_edge("not_built", END)
    builder.add_edge("hold", END)
    return builder.compile(checkpointer=checkpointer)
