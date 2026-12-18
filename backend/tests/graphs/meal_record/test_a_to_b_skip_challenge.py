"""#125 "오늘은 도전 쉬기" across graph A (dinner plan) and graph B (meal record).

R6 passes the parent's start-request choice as top-level
``preferences.skip_challenge_today`` from ``load_menu_context`` (#233). The
household keeps its saved two-week vegetable; only this dinner runs without it,
so graph B asks no taste question.
"""

import pytest
from conftest import base_conditions
from langgraph.checkpoint.memory import InMemorySaver
from test_a_to_b_exceptions import HouseholdTools, plan_until_approval, reply, start_meal_record
from test_graph_b import Tools as MealTools

from app.graphs.menu_choice import dinner_conditions
from app.graphs.runner import InMemoryJobLedger

SAVED = {"vegetable": "브로콜리", "start_date": "2026-11-28", "previous_vegetables": []}
MEAL_DATE = "2026-12-01"


class ChallengeTools(HouseholdTools):
    """Saved broccoli challenge that R3 would keep, plus this job's skip choice."""

    def __init__(self, skip):
        super().__init__()
        self.skip = skip
        self.saved = dict(SAVED)
        self.context_loads = 0
        self.suggest_calls = 0
        self.rank_calls: list[dict] = []

    def load_menu_context(self, household_id, meal_date):
        self.context_loads += 1
        ctx = {**super().load_menu_context(household_id, meal_date)}
        ctx["household_challenge"] = dict(self.saved)
        if self.skip:
            ctx["preferences"] = {"skip_challenge_today": True}
        return ctx

    def suggest_next_challenge(self, conditions, **kwargs):
        self.suggest_calls += 1
        return {"status": "keep", "vegetable": self.saved["vegetable"]}

    def rank_menus(self, conditions, **kw):
        self.rank_calls.append(conditions)
        return super().rank_menus(conditions, **kw)

    def recheck_plan(self, menu_id, version, conditions, presence, **kw):
        # Like R3 ``_served``: the served vegetable comes from this call's conditions.
        result = super().recheck_plan(menu_id, version, conditions, presence, **kw)
        if "menu" not in result and result.get("ok"):
            return {
                **result,
                "challenge_vegetable": (conditions.get("challenge") or {}).get("vegetable"),
            }
        return result


@pytest.fixture
def shared():
    """One job ledger and checkpointer for graphs A and B, as in the #169 path."""
    return InMemoryJobLedger(), InMemorySaver()


def approve_and_eat(shared, tools):
    runner_a, job_a = plan_until_approval(shared, tools)
    job_a = reply(runner_a, job_a, {"approved": True})
    assert (job_a.status, job_a.result_status) == ("done", "approved")
    meal_tools, runner_b, job_b = start_meal_record(shared, job_a.result)
    job_b = reply(runner_b, job_b, {"ate": True}, role="member")
    job_b = reply(runner_b, job_b, {"image_id": None}, role="member")
    return job_a, meal_tools, runner_b, job_b


def test_skip_today_plans_without_the_vegetable_and_asks_no_taste(shared):
    tools = ChallengeTools(skip=True)

    job_a, meal_tools, _, job_b = approve_and_eat(shared, tools)

    # A1: candidates computed once, without the vegetable; the saved setting is not re-judged.
    (ranked,) = tools.rank_calls
    assert "challenge" not in ranked
    assert ranked["preferences"]["skip_challenge_today"] is True
    assert tools.suggest_calls == 0
    # A8 and the A9 re-read (same job, same choice) stay without the vegetable.
    assert tools.context_loads >= 2
    assert all("challenge" not in call["conditions"] for call in tools.a8_calls)
    assert job_a.result["challenge_vegetable"] is None
    # B: an eaten dinner is recorded without a taste question.
    assert (job_b.status, job_b.result_status) == ("done", "approved")
    ((record, _),) = meal_tools.calls["save"]
    assert record["tasted_knowingly"] is None
    # The household's two-week setting is untouched.
    assert tools.saved == SAVED


def test_without_skip_the_kept_vegetable_reaches_the_taste_question(shared):
    tools = ChallengeTools(skip=False)

    job_a, _, _, job_b = approve_and_eat(shared, tools)

    (ranked,) = tools.rank_calls
    assert ranked["challenge"] == {"vegetable": "브로콜리"}
    assert job_a.result["challenge_vegetable"] == "브로콜리"
    assert job_b.pending == {"kind": "confirm_taste", "vegetable": "브로콜리", "plate_state": None}


# #458 (R5 2026-12-18): the vegetable changed during the A9 wait. A9 approves without a
# challenge; B asks about the new vegetable only if the approved menu serves it.
@pytest.mark.parametrize(
    ("current", "asked"),
    [
        ({"vegetable": "당근", "ingredient_id": "tofu"}, "당근"),  # in the approved menu
        ({"vegetable": "당근", "ingredient_id": "carrot"}, None),  # not in the menu
        (None, None),  # skip-today plan or no challenge: the Tool returns nothing
    ],
)
def test_vegetable_changed_before_approval_is_asked_only_if_the_menu_serves_it(
    shared, current, asked
):
    tools = ChallengeTools(skip=False)
    runner_a, job_a = plan_until_approval(shared, tools)
    tools.saved["vegetable"] = "당근"  # the parent saves a new vegetable during the wait
    job_a = reply(runner_a, job_a, {"approved": True})
    assert (job_a.status, job_a.result_status) == ("done", "approved")
    assert job_a.result["challenge_vegetable"] is None
    assert any(row["ingredient_id"] == "tofu" for row in job_a.result["ingredients"])

    meal_tools, runner_b, job_b = start_meal_record(
        shared, job_a.result, MealTools(challenge=current)
    )
    job_b = reply(runner_b, job_b, {"ate": True}, role="member")
    job_b = reply(runner_b, job_b, {"image_id": None}, role="member")

    if asked:
        assert job_b.pending == {"kind": "confirm_taste", "vegetable": asked, "plate_state": None}
        job_b = reply(runner_b, job_b, {"tasted_knowingly": True})
    assert (job_b.status, job_b.result_status) == ("done", "approved")
    ((record, _),) = meal_tools.calls["save"]
    assert record["vegetable"] == asked
    assert record["tasted_knowingly"] is (True if asked else None)


@pytest.mark.parametrize(
    "preferences", [None, {}, {"skip_challenge_today": False}, {"skip_challenge_today": "true"}]
)
def test_only_true_skips(preferences):
    class Judge:
        calls = 0

        def suggest_next_challenge(self, conditions, **kwargs):
            Judge.calls += 1
            return {"status": "keep", "vegetable": "브로콜리"}

    ctx = {"conditions": base_conditions(), "household_challenge": dict(SAVED)}
    if preferences is not None:
        ctx["preferences"] = preferences

    conditions, status = dinner_conditions(ctx, MEAL_DATE, Judge())

    assert status["status"] == "keep"
    assert conditions["challenge"] == {"vegetable": "브로콜리"}
    assert Judge.calls == 1


def test_skip_also_drops_a_pre_resolved_challenge():
    """Older providers put the vegetable straight into conditions; skip still wins."""
    ctx = {
        "conditions": {**base_conditions(), "challenge": {"vegetable": "당근"}},
        "preferences": {"skip_challenge_today": True},
    }

    conditions, status = dinner_conditions(ctx, MEAL_DATE, tools=None)

    assert status == {"status": "skipped"}
    assert "challenge" not in conditions
    assert conditions["preferences"]["skip_challenge_today"] is True
