"""R3 tools plugged into R2's real dinner-plan graph (vision side stubbed)."""

from conftest import all_labels, base_conditions, stock_all
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.dinner_plan import build_dinner_plan_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger
from app.r3 import R3DinnerTools

HOUSEHOLD = "house-1"


class Tools(R3DinnerTools):
    """R3 implementation + stand-ins for the R1/R6 photo methods."""

    def __init__(self, catalog, conditions, inventory, **kw):
        super().__init__(catalog, **kw)
        self._ctx = {"conditions": conditions, "inventory": inventory, "inventory_fresh": True}

    def load_context(self, household_id):
        return self._ctx

    def check_photo_quality(self, image_id):
        return {"ok": True, "reason": None}

    def recognize_fridge(self, image_id):
        return []


def run(tools):
    graph = build_dinner_plan_graph(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    return runner, runner.start("job-1", HOUSEHOLD)


def test_verified_combination_reaches_parent_approval(verified_catalog):
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    runner, job = run(Tools(verified_catalog, cond, stock_all(verified_catalog)))
    assert job.pending["kind"] == "approve_plan"
    assert job.pending["plan"]["combination_id"] == "C001"
    assert job.pending["validation"]["ok"] is True

    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"approved": True})
    assert (job.status, job.result_status) == ("done", "approved")


def test_unconfirmed_label_holds_without_retry(verified_catalog):
    cond = base_conditions()
    _, job = run(Tools(verified_catalog, cond, stock_all(verified_catalog)))
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"
    assert "label_unconfirmed" in {e["code"] for e in job.result["details"]["needs_confirmation"]}


def test_seed_candidates_never_reach_approval(seed):
    cond = base_conditions(product_labels=all_labels(seed))
    _, job = run(Tools(seed, cond, stock_all(seed), statuses=("candidate",)))
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"


def test_no_combination_offers_only_preferences_then_plans(verified_catalog):
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    stock = [i for i in stock_all(verified_catalog) if i["ingredient_id"] != "onion"]
    runner, job = run(Tools(verified_catalog, cond, stock))
    assert job.pending["kind"] == "choose_alternative"
    assert [o["id"] for o in job.pending["options"]] == ["allow_shopping"]

    job = runner.resume(
        job.job_id, HOUSEHOLD, "parent", job.version, {"option_id": "allow_shopping"}
    )
    assert job.pending["kind"] == "approve_plan"
    assert job.pending["plan"]["shortage"]["to_buy"] == ["onion"]
    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"approved": True})
    assert (job.status, job.result_status) == ("done", "approved")


def test_allergy_with_no_safe_combination_holds(verified_catalog):
    cond = base_conditions(allergies=["닭고기"], product_labels=all_labels(verified_catalog))
    _, job = run(Tools(verified_catalog, cond, stock_all(verified_catalog)))
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "no_changeable_condition"


def test_unparseable_allergy_holds_instead_of_crashing(verified_catalog):
    cond = base_conditions(allergies=["모름"], product_labels=all_labels(verified_catalog))
    _, job = run(Tools(verified_catalog, cond, stock_all(verified_catalog)))
    assert (job.status, job.result_status) == ("done", "held")
    found = {e["code"] for e in job.result["details"]["needs_confirmation"]}
    assert "allergy_unresolved" in found


def test_required_unknown_quantity_holds_before_parent_approval(verified_catalog):
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    stock = stock_all(verified_catalog)
    for item in stock:
        if item["ingredient_id"] == "chicken_thigh":
            item.update(value=None, confirmed=False)
    _, job = run(Tools(verified_catalog, cond, stock))
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"
    assert "inventory_quantity_unknown" in {
        entry["code"] for entry in job.result["details"]["needs_confirmation"]
    }


def test_approval_holds_when_inventory_changes_after_preview(verified_catalog):
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    tools = Tools(verified_catalog, cond, stock_all(verified_catalog))
    runner, job = run(tools)
    assert job.pending["kind"] == "approve_plan"
    tools._ctx["inventory"] = []

    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"approved": True})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "validation_failed"
    assert "shopping_limit_exceeded" in {entry["code"] for entry in job.result["details"]["issues"]}


def test_approval_holds_when_household_conditions_change_after_preview(verified_catalog):
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    tools = Tools(verified_catalog, cond, stock_all(verified_catalog))
    runner, job = run(tools)
    assert job.pending["kind"] == "approve_plan"
    tools._ctx["conditions"] = {**cond, "allergies": ["닭고기"]}

    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"approved": True})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "validation_failed"
    assert "allergen_hit" in {entry["code"] for entry in job.result["details"]["issues"]}


def test_approval_uses_inventory_confirmed_during_current_job(verified_catalog):
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    tools = Tools(verified_catalog, cond, [])
    tools._ctx["inventory_fresh"] = False
    runner, job = run(tools)
    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"image_id": "img-1"})
    stock = [{"name": item["ingredient_id"], **item} for item in stock_all(verified_catalog)]
    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"inventory": stock})
    assert job.pending["kind"] == "approve_plan"

    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
