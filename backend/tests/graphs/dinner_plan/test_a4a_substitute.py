"""A4a through graph A and real R3 validation, with R6 lookups stubbed."""

from copy import deepcopy

import pytest
from conftest import base_conditions
from graph_a_fakes import SOY, TOFU, Tools, menu
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer, JobForbidden
from app.planning.menu_tools import R3MenuTools

HOME = "house-1"
DAY = "2026-12-01"
PRODUCT = {
    "product_id": "partner-mock-001",
    "name": "두부 채소 도시락",
    "is_partner": True,
    "source": "partner_mock",
    "food_groups": ["채소", "단백질"],
    "product_facts": {
        "product_id": "partner-mock-001",
        "label_hash": "sha256:original",
        "allergy_numbers": [5],
        "flagged_allergens": ["soybean"],
        "unknown_components": [],
    },
}


class SubstituteTools(Tools):
    def __init__(self, seed):
        super().__init__(menu([TOFU], [SOY]))
        self.r3 = R3MenuTools(seed)
        self.partner_display = True
        self.candidates = [deepcopy(PRODUCT)]
        self.current = deepcopy(PRODUCT)
        self.allergies = []
        self.candidate_reads = []
        self.product_reads = []

    def load_menu_context(self, household_id, meal_date):
        assert (household_id, meal_date) == (HOME, DAY)
        return {"conditions": base_conditions(allergies=self.allergies), "school_source_id": None}

    def load_substitute_candidates(self, household_id, meal_date):
        self.candidate_reads.append((household_id, meal_date))
        return {"partner_display": self.partner_display, "candidates": self.candidates}

    def load_product_facts(self, household_id, product_id):
        self.product_reads.append((household_id, product_id))
        return self.current if self.partner_display else None

    def check_substitute_product(self, conditions, product, *, seen_label_hash=None):
        return self.r3.check_substitute_product(
            conditions, product, seen_label_hash=seen_label_hash
        )


def start(tools):
    graph = build_graph("dinner_plan", tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    job = runner.start("dinner-job", HOME, {"meal_date": DAY})
    return runner, job


def answer(runner, job, payload, role="parent"):
    return runner.resume(job.job_id, HOME, role, job.version, payload, actor_id="actor-1")


def test_offers_first_valid_product_and_requires_final_parent_approval(seed):
    tools = SubstituteTools(seed)
    unknown = deepcopy(PRODUCT)
    unknown["product_facts"]["allergy_numbers"] = []
    later = {**PRODUCT, "name": "나중에 있는 후보"}
    tools.candidates = [unknown, deepcopy(PRODUCT), later]

    runner, job = start(tools)
    job = answer(runner, job, {"cannot_cook": True})

    shown = {
        "product_id": PRODUCT["product_id"],
        "name": PRODUCT["name"],
        "is_partner": True,
        "source": "partner_mock",
        "label_hash": "sha256:original",
    }
    assert job.pending == {"kind": "choose_substitute", "product": shown}
    with pytest.raises(JobForbidden):
        answer(runner, job, {"accepted": True}, role="member")
    for payload in ({"accepted": 1}, {"accepted": True, "label_hash": "forged"}):
        with pytest.raises(InvalidAnswer):
            answer(runner, job, payload)

    job = answer(runner, job, {"accepted": True})
    assert job.pending == {"kind": "approve_substitute", "product": shown}
    with pytest.raises(JobForbidden):
        answer(runner, job, {"approved": True}, role="member")
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"approved": "true"})

    job = answer(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "substitute")
    assert job.result == {
        "status": "substitute",
        "accepted": True,
        "product": shown,
        "menu": {"name": PRODUCT["name"]},
        "food_groups": ["단백질", "채소"],
        "challenge_vegetable": None,
    }
    assert tools.candidate_reads == [(HOME, DAY)]
    assert tools.product_reads == [(HOME, shown["product_id"])] * 2
    assert tools.vision_requests == []


@pytest.mark.parametrize("block", ["consent", "no_candidates", "allergen"])
def test_unavailable_or_unsafe_candidates_are_held(seed, block):
    tools = SubstituteTools(seed)
    if block == "consent":
        tools.partner_display = False
    elif block == "no_candidates":
        tools.candidates = []
    else:
        tools.allergies = ["대두"]
    runner, job = start(tools)

    job = answer(runner, job, {"cannot_cook": True})

    assert job.result == {"status": "held", "reason": "no_substitute"}
    assert job.pending is None
    assert tools.product_reads == []


@pytest.mark.parametrize("final_wait", [False, True])
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("consent", "no_substitute"),
        ("missing", "no_substitute"),
        ("changed_label", "needs_confirmation"),
        ("new_allergy", "validation_failed"),
    ],
)
def test_rechecks_current_data_after_both_parent_waits(seed, final_wait, change, reason):
    tools = SubstituteTools(seed)
    runner, job = start(tools)
    job = answer(runner, job, {"cannot_cook": True})
    if final_wait:
        job = answer(runner, job, {"accepted": True})
    if change == "consent":
        tools.partner_display = False
    elif change == "missing":
        tools.current = None
    elif change == "changed_label":
        tools.current["product_facts"]["label_hash"] = "sha256:changed"
    else:
        tools.allergies = ["대두"]

    job = answer(runner, job, {"approved": True} if final_wait else {"accepted": True})

    assert job.result == {"status": "held", "reason": reason}
    assert job.pending is None
    assert tools.candidate_reads == [(HOME, DAY)]


@pytest.mark.parametrize("final_wait", [False, True])
def test_parent_can_decline_without_a_second_offer(seed, final_wait):
    tools = SubstituteTools(seed)
    runner, job = start(tools)
    job = answer(runner, job, {"cannot_cook": True})
    if final_wait:
        job = answer(runner, job, {"accepted": True})

    job = answer(runner, job, {"approved": False} if final_wait else {"accepted": False})

    assert job.result == {"status": "rejected"}
    assert job.pending is None
    assert tools.candidate_reads == [(HOME, DAY)]
    assert len(tools.product_reads) == int(final_wait)
