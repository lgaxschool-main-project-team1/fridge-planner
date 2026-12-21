"""#309: tasting rates of all consenting households reach R3's ranking."""

from contextlib import nullcontext
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from test_menu_choice import FakeTools, start

from app.db.meal_records import read_shared_taste_records
from app.jobs.worker_claim import ClaimedJob
from app.worker import tools_factory

RATES = [
    {
        "menu_id": "M1",
        "vegetable": "당근",
        "households": 5,
        "recorded": 5,
        "tasted": 5,
        "rate": 1.0,
    }
]


class SuccessTools(FakeTools):
    def __init__(self, rates):
        super().__init__()
        self.rates = rates

    def load_challenge_success(self):
        if isinstance(self.rates, Exception):
            raise self.rates
        return self.rates


def rank_call(tools):
    [kwargs] = [kw for name, kw in tools.calls if name == "rank_menus"]
    return kwargs


def test_rates_are_saved_with_the_job_and_passed_once():
    tools = SuccessTools(RATES)
    runner, job = start(tools)

    assert rank_call(tools)["challenge_success"] == RATES
    values = runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values
    assert values["challenge_success"] == RATES


@pytest.mark.parametrize("rates", [[], None, RuntimeError("store down")])
def test_without_rates_the_call_is_unchanged(rates):
    tools = SuccessTools(rates)
    _, job = start(tools)

    assert "challenge_success" not in rank_call(tools)
    assert job.pending["kind"] == "choose_menu"


def test_worker_returns_only_the_aggregate_of_consenting_households(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [
        *((f"H{n}", "C001", "당근", "true" if n else "false") for n in range(5)),
        ("H0", None, "당근", "true"),  # a plan without a menu ID is left out
    ]
    job = ClaimedJob(str(uuid4()), str(uuid4()), "dinner_plan", 1, {})
    tools = tools_factory.DinnerPlanTools(job, tools_factory._dinner_catalog())
    monkeypatch.setattr(tools_factory, "open_mysql", lambda: nullcontext(connection))

    [rate] = tools.load_challenge_success()
    assert rate == {
        "menu_id": "C001",
        "vegetable": "당근",
        "households": 5,
        "recorded": 5,
        "tasted": 4,
        "rate": 0.8,
    }
    assert "c.product_improvement" in cursor.execute.call_args.args[0]

    monkeypatch.setattr(tools_factory, "open_mysql", Mock(side_effect=OSError("down")))
    assert tools.load_challenge_success() == []


def test_an_answer_keeps_true_and_false_apart():
    connection = MagicMock()
    connection.cursor.return_value.fetchall.return_value = [
        ("H1", "C001", "당근", "true"),
        ("H2", "C001", "당근", "false"),
    ]
    assert [r["tasted_knowingly"] for r in read_shared_taste_records(connection)] == [True, False]
