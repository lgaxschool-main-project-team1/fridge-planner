"""Test-only runner for the A5-A6 loop on its own.

Graph A (``app.graphs.graph_a``) is the only real entry point. This harness lets
the A5-A6 tests drive ``fridge_check`` without A1-A4. Like graph A's draft stops,
it ends with ``held(next_step_not_built)`` and the R3 hand-off data, so it never
reports ``approved`` (that comes only from the A9 parent approval).
"""

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.graphs.fridge_check import (
    FridgeCheckState,
    FridgeCheckTools,
    add_fridge_check_nodes,
    pending_ingredients,
    to_r3_presence,
)
from app.graphs.graph_a import NOT_BUILT
from app.graphs.state import CommonState


class HarnessState(CommonState, FridgeCheckState, total=False):
    pass


def build_fridge_check_graph(tools: FridgeCheckTools, checkpointer):
    def finish(state: HarnessState) -> dict:
        result: dict[str, Any] = {"status": "held", "reason": NOT_BUILT, **to_r3_presence(state)}
        result["ingredient_checks"] = list(state.get("ingredient_checks") or [])
        # Non-empty only when the budget ran out on an earlier visit; A8 needs it empty.
        result["unresolved_ingredient_ids"] = [
            item["ingredient_id"] for item in pending_ingredients(state)
        ]
        return {"stage": "fridge_done", "result": result}

    builder = StateGraph(HarnessState)
    add_fridge_check_nodes(builder, tools, exit_to="fridge_done")
    builder.add_node("fridge_done", finish)
    builder.add_edge(START, "fridge_start")
    builder.add_edge("fridge_done", END)
    return builder.compile(checkpointer=checkpointer)
