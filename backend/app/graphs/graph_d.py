"""Graph D (monthly_report): month summary, next-month menus, screen data.

Skeleton (2026-11-27 R2, docs/04 section 6-6; state.md section 9 item 7 open):

D1 R6 ``load_report_data`` -> R3 ``monthly_report``   recorded meals only
D2 R3 ``suggest_next_month_menus``                    reviewed menus, safety rechecked
D3 verify                                             drop anything outside the rules
D4 screen data                                        "기록된 끼니 기준", no auto send

Rules kept here (CLAUDE.md, planning doc graph D):
- Counts come from R3 Tools only. School lunch (provided) and confirmed
  dinners stay separate; unconfirmed or missing meals are never counted as
  eaten or not eaten, and the screen says the basis is recorded meals.
- No wait point: the job runs to the end. Auto delivery and payment are not built.
- Next-month menus need known allergy status (R3 returns none otherwise); the
  screen then shows why instead of an empty list.
- No calories or intake claims; food groups and taste counts only.

The demo uses 30 days of mock data from R6 (format: state.md section 9 item 7,
R2 proposal below until R6/R5 agree).
"""

from datetime import date
from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph

from app.graphs.state import CommonState
from app.r3.meal_records import monthly_report

BASIS = "recorded_meals"  # screen: "기록된 끼니 기준"
MENU_FIELDS = ("menu_id", "version", "name", "main_food_group")
DATA_SOURCES = frozenset({"mock", "stored"})  # screen: "가상 30일 데이터" for mock (R6 #89)


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_menu(menu: Any) -> bool:
    """Shape and types of one R3 next-month menu (R6 #89: None or lists must not pass)."""
    if not isinstance(menu, dict) or any(key not in menu for key in MENU_FIELDS):
        return False
    version = menu["version"]
    group = menu["main_food_group"]
    return (
        _text(menu["menu_id"])
        and _text(menu["name"])
        and isinstance(version, int)
        and not isinstance(version, bool)
        and (group is None or _text(group))
    )


class MonthlyReportTools(Protocol):
    def load_report_data(self, household_id: str, child_id: str, month: str) -> dict[str, Any]:
        """R6 (proposal): stored or mock 30-day data for one child and month.

        {"conditions": {...}, "school_source_id": str | None,
         "school_meals": [...],   # confirmed lunch rows (build_school_meal shape)
         "dinners": [...],        # build_meal_record rows
         "recent_menu_ids": [...],
         "data_source": "mock" | "stored"}

        Missing ``conditions`` still builds the report; next-month menus are
        then left empty as ``allergy_unconfirmed`` (R6·R3 #89).
        """
        ...

    def suggest_next_month_menus(
        self, conditions: dict[str, Any], summary: dict[str, Any], *, recent_menu_ids=()
    ) -> list[dict[str, Any]]:
        """R3 ``R3MenuTools.suggest_next_month_menus`` (safety rechecked)."""
        ...


class MonthlyReportState(CommonState, total=False):
    # Input: child alias ID and the month as "YYYY-MM".
    child_id: str
    month: str
    conditions: dict[str, Any]
    recent_menu_ids: list[str]
    data_source: str | None
    report: dict[str, Any]
    menus: list[dict[str, Any]]
    menu_note: str | None


def _month_start(month: Any) -> date:
    if not isinstance(month, str) or len(month) != 7:
        raise ValueError("month must be YYYY-MM")
    return date.fromisoformat(f"{month}-01")


def build_graph_d(tools: MonthlyReportTools, checkpointer):
    if checkpointer is None:
        raise ValueError("graph D needs a checkpointer (job ledger and replay)")

    def aggregate(state: MonthlyReportState) -> dict[str, Any]:
        start = _month_start(state.get("month"))
        child_id = state.get("child_id")
        if not isinstance(child_id, str) or not child_id.strip():
            raise ValueError("child_id is required")
        data = tools.load_report_data(state["household_id"], child_id, state["month"])
        report = monthly_report(
            start,
            data.get("school_meals") or [],
            data.get("dinners") or [],
            household_id=state["household_id"],
            child_id=child_id,
            school_source_id=data.get("school_source_id"),
        )
        conditions = data.get("conditions")
        source = data.get("data_source")
        return {
            "stage": "aggregate",
            "conditions": dict(conditions) if isinstance(conditions, dict) else {},
            "recent_menu_ids": list(data.get("recent_menu_ids") or []),
            "data_source": source if source in DATA_SOURCES else None,
            "report": report,
            "hold_reason": None,
            "result": None,
        }

    def plan(state: MonthlyReportState) -> dict[str, Any]:
        if state["conditions"].get("allergy_status") != "known":
            # R3 returns nothing without known allergy status; do not call it
            # with missing conditions (verify explains the empty list).
            return {"stage": "plan", "menus": []}
        menus = tools.suggest_next_month_menus(
            state["conditions"],
            state["report"]["summary"],
            recent_menu_ids=state["recent_menu_ids"],
        )
        return {"stage": "plan", "menus": list(menus or [])}

    def verify(state: MonthlyReportState) -> dict[str, Any]:
        # R3 already rechecked safety; here only the shape and the scope are kept.
        seen: set[str] = set()
        menus = []
        for menu in state.get("menus", []):
            if not _valid_menu(menu):
                continue
            if menu["menu_id"] in seen:
                continue
            seen.add(menu["menu_id"])
            menus.append({key: menu[key] for key in MENU_FIELDS})
        note = None
        if state["conditions"].get("allergy_status") != "known":
            menus, note = [], "allergy_unconfirmed"
        elif not menus:
            note = "no_reviewed_menu"
        return {"stage": "verify", "menus": menus, "menu_note": note}

    def build_screen(state: MonthlyReportState) -> dict[str, Any]:
        report = state["report"]
        summary = report["summary"]
        return {
            "stage": "build_screen",
            "result": {
                "status": "approved",
                "month": report["month"],
                "basis": BASIS,
                "data_source": state.get("data_source"),
                "school_lunch": summary["school_lunch"],
                "dinner": summary["dinner"],
                "tastes": summary["tastes"],
                "taste_total": summary["taste_total"],
                "conflicts": summary["conflicts"],
                "weeks": report["weeks"],
                "next_month_menus": state["menus"],
                "next_month_note": state.get("menu_note"),
                "auto_send": False,
            },
        }

    graph = StateGraph(MonthlyReportState)
    for node in (aggregate, plan, verify, build_screen):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "aggregate")
    graph.add_edge("aggregate", "plan")
    graph.add_edge("plan", "verify")
    graph.add_edge("verify", "build_screen")
    graph.add_edge("build_screen", END)
    return graph.compile(checkpointer=checkpointer)
