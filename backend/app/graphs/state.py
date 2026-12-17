"""Common graph state shared by graphs A/B/C (proposal, docs/04 section 6-4).

The status version, pending confirmation and permission data live in the job
ledger, not here. The LangGraph checkpoint only exists to resume the graph.
"""

from typing import Any, Literal, TypedDict

GraphName = Literal[
    "dinner_plan", "meal_record", "school_meal", "monthly_report", "stock_scan", "stock_video"
]


class CommonState(TypedDict, total=False):
    job_id: str
    graph: GraphName
    household_id: str
    stage: str
    hold_reason: str | None
    result: dict[str, Any] | None
