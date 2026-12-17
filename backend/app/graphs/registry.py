"""Graph name -> builder, the single place the Worker picks a graph (R2).

The job ledger stores ``graph`` (``GraphName`` in ``state.py``). The Worker
(``app.worker.tasks``) calls ``build_graph`` with that name, so swapping a graph's
implementation only changes this table, not R6's job code.

When a builder changes under the same name, jobs already ``waiting`` would resume
from the old graph's checkpoint in the new graph. Raise ``schema_version`` with
the change so those jobs move to ``expired`` (state.md section 5, R6 #59 review).

``dinner_plan`` runs graph A (planning doc 2026-11-26 revision, p.13).
"""

from collections.abc import Callable
from typing import Any

from app.graphs.graph_a import build_graph_a
from app.graphs.graph_b import build_graph_b
from app.graphs.graph_c import build_graph_c
from app.graphs.graph_d import build_graph_d
from app.graphs.stock_scan import build_stock_scan_graph
from app.graphs.stock_video import build_stock_video_graph

GRAPH_BUILDERS: dict[str, Callable[..., Any]] = {
    "dinner_plan": build_graph_a,
    "school_meal": build_graph_c,
    "meal_record": build_graph_b,
    "monthly_report": build_graph_d,
    # R6 #329: fridge photo -> ingredient suggestions, no wait point.
    "stock_scan": build_stock_scan_graph,
    # R6 #125 (가): fridge videos -> in/out presence suggestions, no wait point.
    "stock_video": build_stock_video_graph,
}


def build_graph(name: str, tools: Any, checkpointer) -> Any:
    """Compile the graph stored on a job. Unknown names fail loudly."""
    try:
        builder = GRAPH_BUILDERS[name]
    except KeyError:
        raise ValueError(f"Unsupported graph: {name}") from None
    return builder(tools, checkpointer=checkpointer)
