"""Graph D (monthly_report) through the registry, the runner and R3 monthly_report."""

from datetime import date

import pytest
from conftest import all_labels, base_conditions
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_d import BASIS, build_graph_d
from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger
from app.r3.meal_records import build_meal_record
from app.r3.menu_tools import R3MenuTools

HOUSEHOLD = "house-1"
CHILD = "child-별님"
SOURCE = "neis:B10:7010057"
MENU = {"menu_id": "C001", "version": 3, "name": "두부 채소 카레", "main_food_group": "단백질"}


def dinner(day, ate, *, tasted=None, groups=("곡류", "채소")):
    return build_meal_record(
        household_id=HOUSEHOLD,
        child_id=CHILD,
        meal_date=date(2026, 11, day),
        plan_id=f"plan-{day}",
        ate=ate,
        vegetable="브로콜리" if ate else None,
        tasted_knowingly=tasted,
        food_groups=groups,
    )


def lunch(day):
    return {
        "source_id": SOURCE,
        "date": date(2026, 11, day).isoformat(),
        "meal": "lunch",
        "status": "ok",
        "items": [{"menu": "흰쌀밥", "food_groups": ["곡류"], "food_group_source": "reviewed"}],
    }


class Tools:
    """R6 mock month data; R3 next-month suggestion is a stub returning ``menus``."""

    def __init__(self, conditions=None, menus=None, extra=None):
        self.conditions = conditions or base_conditions()
        self.menus = [MENU] if menus is None else menus
        self.extra = {"data_source": "mock"} if extra is None else extra
        self.calls: dict[str, list] = {}

    def load_report_data(self, household_id, child_id, month):
        self.calls.setdefault("load", []).append((household_id, child_id, month))
        data = {
            "conditions": self.conditions,
            "school_source_id": SOURCE,
            "school_meals": [lunch(3), lunch(4)],
            "dinners": [dinner(3, True, tasted=True), dinner(4, False), dinner(5, None)],
            "recent_menu_ids": ["C009"],
            **self.extra,
        }
        return {key: value for key, value in data.items() if value is not ...}

    def suggest_next_month_menus(self, conditions, summary, *, recent_menu_ids=()):
        self.calls.setdefault("suggest", []).append((summary, list(recent_menu_ids)))
        return self.menus


def run(tools, inputs=None):
    graph = build_graph("monthly_report", tools, checkpointer=InMemorySaver())
    ledger = InMemoryJobLedger()
    runner = GraphRunner(graph, "monthly_report", ledger)
    return runner.start("job-1", HOUSEHOLD, inputs or {"child_id": CHILD, "month": "2026-11"})


def test_report_runs_to_the_end_without_waiting():
    tools = Tools()
    job = run(tools)

    assert (job.status, job.result_status) == ("done", "approved")
    assert tools.calls["load"] == [(HOUSEHOLD, CHILD, "2026-11")]
    result = job.result
    assert (result["month"], result["basis"], result["auto_send"]) == ("2026-11", BASIS, False)
    assert result["next_month_menus"] == [MENU]
    assert result["next_month_note"] is None


def test_counts_use_recorded_meals_only():
    result = run(Tools()).result

    # Lunch (provided) and dinner (confirmed) stay separate.
    assert result["school_lunch"]["confirmed_meals"] == 2
    assert result["dinner"]["confirmed_meals"] == 1
    assert result["dinner"]["not_eaten_meals"] == 1
    assert result["dinner"]["unconfirmed_meals"] == 1  # not counted as eaten
    assert result["dinner"]["food_groups"] == {"곡류": 1, "채소": 1}
    assert result["tastes"] == {"브로콜리": 1}
    assert len(result["weeks"]) >= 4


def test_suggestion_gets_the_month_summary_and_recent_menus():
    tools = Tools()
    run(tools)

    ((summary, recent),) = tools.calls["suggest"]
    assert summary["dinner"]["confirmed_meals"] == 1
    assert recent == ["C009"]


def test_unknown_allergy_status_shows_no_menus_with_a_reason():
    tools = Tools(conditions=base_conditions(allergy_status="unknown"))
    result = run(tools).result

    assert result["next_month_menus"] == []
    assert result["next_month_note"] == "allergy_unconfirmed"


def test_malformed_and_duplicate_menus_are_dropped():
    broken = {"menu_id": "C002", "name": "이름만"}
    extra = {**MENU, "calories": 500}  # fields outside the screen are not passed on
    result = run(Tools(menus=[MENU, extra, broken])).result

    assert result["next_month_menus"] == [MENU]


@pytest.mark.parametrize(
    "bad",
    [
        {**MENU, "name": None},
        {**MENU, "name": "  "},
        {**MENU, "menu_id": ["C001"]},  # unhashable: must not raise TypeError
        {**MENU, "version": "3"},
        {**MENU, "version": True},
        {**MENU, "main_food_group": 1},
    ],
)
def test_menus_with_wrong_types_are_dropped(bad):
    other = {**MENU, "menu_id": "C003", "main_food_group": None}
    job = run(Tools(menus=[bad, other]))

    assert job.status == "done"
    assert job.result["next_month_menus"] == [other]


@pytest.mark.parametrize("conditions", [..., None, "known"])
def test_missing_conditions_still_builds_the_report(conditions):
    tools = Tools(extra={"conditions": conditions})
    job = run(tools)

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["dinner"]["confirmed_meals"] == 1  # report is kept
    assert job.result["next_month_menus"] == []
    assert job.result["next_month_note"] == "allergy_unconfirmed"
    assert "suggest" not in tools.calls  # R3 is not asked without conditions


@pytest.mark.parametrize(
    ("source", "shown"),
    [("mock", "mock"), ("stored", "stored"), ("live", None), (..., None)],
)
def test_data_source_is_passed_to_the_screen(source, shown):
    result = run(Tools(extra={"data_source": source})).result

    assert result["data_source"] == shown


def test_no_reviewed_menu_is_explained():
    result = run(Tools(menus=[])).result

    assert result["next_month_menus"] == []
    assert result["next_month_note"] == "no_reviewed_menu"


@pytest.mark.parametrize(
    "inputs",
    [
        {"child_id": CHILD, "month": "2026-13"},
        {"child_id": CHILD},
        {"child_id": "", "month": "2026-11"},
    ],
)
def test_bad_input_fails_the_job(inputs):
    graph = build_graph("monthly_report", Tools(), checkpointer=InMemorySaver())
    ledger = InMemoryJobLedger()
    with pytest.raises(ValueError):
        GraphRunner(graph, "monthly_report", ledger).start("job-1", HOUSEHOLD, inputs)
    assert ledger.get("job-1").status == "failed"


def test_requires_checkpointer():
    with pytest.raises(ValueError, match="checkpointer"):
        build_graph_d(Tools(), checkpointer=None)


class R3Tools(R3MenuTools):
    """Real R3 next-month suggestion; R6 month data is the mock above."""

    def __init__(self, catalog, conditions):
        super().__init__(catalog)
        self._mock = Tools(conditions=conditions)

    def load_report_data(self, household_id, child_id, month):
        return self._mock.load_report_data(household_id, child_id, month)


def test_real_r3_suggests_reviewed_menus(verified_catalog):
    labels = all_labels(verified_catalog)
    # Current product IDs must match the label proofs (R3 #67).
    conditions = base_conditions(
        product_labels=labels,
        current_product_ids={iid: label["product_id"] for iid, label in labels.items()},
    )
    result = run(R3Tools(verified_catalog, conditions)).result

    assert result["next_month_menus"]
    assert all(
        set(menu) == {"menu_id", "version", "name", "main_food_group"}
        for menu in result["next_month_menus"]
    )
