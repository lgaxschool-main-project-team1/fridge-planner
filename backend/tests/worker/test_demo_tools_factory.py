"""The #125 demo factory lives in infra/ and is mounted into the demo Worker."""

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer
from app.jobs.worker_claim import ClaimedJob
from app.planning.catalog import load_catalog
from app.worker import tools_factory

DEMO_FILE = Path(__file__).resolve().parents[3] / "infra/worker/demo/demo_tools_factory.py"
DAY = "2026-12-01"


@pytest.fixture
def demo():
    spec = importlib.util.spec_from_file_location("demo_tools_factory", DEMO_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_to_resolve(monkeypatch, tools_module, catalog, allergies):
    # Labels are read for what the family avoids, so label-flow tests use a 땅콩 family.
    job = ClaimedJob(str(uuid4()), str(uuid4()), "dinner_plan", 2, {})
    monkeypatch.setattr(tools_module, "_dinner_catalog", lambda: catalog)
    monkeypatch.setattr(
        tools_factory,
        "build_menu_context",
        lambda *args, **kwargs: {
            "conditions": {"allergy_status": "known", "allergies": allergies},
            "school_source_id": None,
            "food_group_counts": {},
        },
    )
    runner = GraphRunner(
        build_graph(job.graph, tools_module.tools_for_job(job), checkpointer=InMemorySaver()),
        job.graph,
        InMemoryJobLedger(),
    )
    record = runner.start(job.job_id, job.household_id, {"meal_date": DAY})

    def reply(answer):
        nonlocal record
        record = runner.resume(
            job.job_id, job.household_id, "parent", record.version, answer, actor_id="parent-1"
        )
        return record

    if record.pending is None:
        return record, reply
    reply({"candidate_id": record.pending["options"][0]["candidate_id"]})
    while record.pending["kind"] == "submit_fridge_image":
        reply({"image_id": str(uuid4())})
    reply(
        {
            "items": [
                {"ingredient_id": item["ingredient_id"], "present": True}
                for item in record.pending["items"]
            ]
        }
    )
    return record, reply


def label_answers(pending):
    return {
        "items": [
            {
                "ingredient_id": item["ingredient_id"],
                "resolution": "label_checked_ok",
                "basis": "product_label",
                "product_id": f"mock:{item['ingredient_id']}",
                "proof_id": f"mock-proof:{item['ingredient_id']}",
                **(
                    {"label_hash": label["label_hash"]}
                    if (
                        label := next(
                            (
                                check
                                for check in item["checks"]
                                if check["type"] == "label_unchecked"
                            ),
                            {},
                        )
                    ).get("label_hash")
                    else {}
                ),
            }
            for item in pending["items"]
        ]
    }


def test_demo_proofs_let_the_dinner_plan_reach_approval(monkeypatch, demo, verified_catalog):
    record, reply = run_to_resolve(monkeypatch, demo, verified_catalog, ["땅콩"])
    assert record.pending["kind"] == "resolve_ingredients"
    assert {item["ingredient_id"] for item in record.pending["items"]} <= set(
        demo.MOCK_PRODUCT_ALLERGENS
    )
    # The screen shows which product to check (#186), so the app can answer with it.
    for item in record.pending["items"]:
        label = next(c for c in item["checks"] if c["type"] == "label_unchecked")
        assert label["product_id"] == f"mock:{item['ingredient_id']}"
        assert len(label["label_hash"]) == 64

    record = reply(label_answers(record.pending))
    assert record.pending["kind"] == "approve_plan"

    record = reply({"approved": True})
    assert (record.status, record.result_status) == ("done", "approved")


def test_default_factory_still_holds_without_proofs(monkeypatch, demo, verified_catalog):
    record, reply = run_to_resolve(monkeypatch, tools_factory, verified_catalog, ["땅콩"])
    # No current product: the label check is not offered at all (#186).
    for item in record.pending["items"]:
        assert "label_checked_ok" not in item["allowed"]
    with pytest.raises(InvalidAnswer):
        reply(label_answers(record.pending))

    items = [
        {"ingredient_id": item["ingredient_id"], "resolution": "unresolved"}
        for item in record.pending["items"]
    ]
    record = reply({"items": items})

    assert (record.status, record.result_status) == ("done", "held")
    assert record.result["reason"] == "needs_confirmation"


def test_registered_allergen_excludes_the_menu_before_any_proof(
    monkeypatch, demo, verified_catalog
):
    record, _ = run_to_resolve(monkeypatch, demo, verified_catalog, ["대두"])

    assert (record.status, record.result_status) == ("done", "held")
    assert record.result["reason"] == "no_candidate"


def test_allergy_registered_while_waiting_is_not_bypassed_by_demo_proofs(
    monkeypatch, demo, verified_catalog
):
    allergies = ["땅콩"]
    record, reply = run_to_resolve(monkeypatch, demo, verified_catalog, allergies)
    assert record.pending["kind"] == "resolve_ingredients"

    allergies.append("밀")
    record = reply(label_answers(record.pending))

    assert (record.status, record.result_status) == ("done", "held")
    assert record.result["reason"] == "no_safe_menu"


def test_mock_proofs_cover_every_processed_ingredient_of_the_demo_menu(demo):
    catalog = load_catalog()
    menu = max(
        (combo for combo in catalog.combos if combo["combo_id"] == "C001"),
        key=lambda combo: combo["version"],
    )
    processed = {
        row["ingredient_id"]
        for row in menu["ingredients"]
        if catalog.ingredients[row["ingredient_id"]]["processed"]
    }

    assert processed <= set(demo.MOCK_PRODUCT_ALLERGENS)
    for ingredient_id in processed:
        expected = set(catalog.ingredients[ingredient_id]["allergens"])
        assert expected <= set(demo.MOCK_PRODUCT_ALLERGENS[ingredient_id])


def test_demo_rejects_hash_from_an_earlier_label(monkeypatch, demo, verified_catalog):
    record, reply = run_to_resolve(monkeypatch, demo, verified_catalog, ["땅콩"])
    answers = label_answers(record.pending)
    monkeypatch.setattr(demo, "MOCK_LABEL_REVISION", 2)

    record = reply(answers)
    assert (record.status, record.result_status) == ("done", "held")
    assert record.result["reason"] == "needs_confirmation"


def test_demo_products_and_proofs_share_same_mock_source(demo, verified_catalog):
    job = ClaimedJob(str(uuid4()), str(uuid4()), "dinner_plan", 2, {})
    tools = demo.DemoDinnerPlanTools(job, verified_catalog)
    context = tools.load_label_context(job.household_id, ["soy_sauce", "unknown"])
    product = context["product_facts"]["soy_sauce"]
    proof = context["label_proofs"]["mock-proof:soy_sauce"]
    assert context["current_product_ids"] == {"soy_sauce": product["product_id"]}
    assert product["product_id"] == proof["product_id"]
    assert product["label_hash"] == proof["label_hash"]
    assert product["allergy_numbers"] == [5, 6]
    assert product["flagged_allergens"] == proof["allergens"]

    with pytest.raises(ValueError, match="household"):
        tools.load_label_context(str(uuid4()), ["soy_sauce"])


def test_demo_holds_when_displayed_hash_is_omitted(monkeypatch, demo, verified_catalog):
    record, reply = run_to_resolve(monkeypatch, demo, verified_catalog, ["땅콩"])
    answers = label_answers(record.pending)
    answers["items"][0].pop("label_hash")

    record = reply(answers)

    assert (record.status, record.result_status) == ("done", "held")
    assert record.result["reason"] == "needs_confirmation"


@pytest.mark.parametrize("matching_proof", [True, False])
def test_legacy_label_confirmation_still_checks_product_proof(
    monkeypatch, demo, verified_catalog, matching_proof
):
    load_context = demo.DemoDinnerPlanTools.load_label_context

    def load_legacy_context(self, household_id, ingredient_ids):
        context = load_context(self, household_id, ingredient_ids)
        context["product_facts"] = {}
        for proof in context["label_proofs"].values():
            proof.pop("label_hash")
        return context

    monkeypatch.setattr(demo.DemoDinnerPlanTools, "load_label_context", load_legacy_context)
    record, reply = run_to_resolve(monkeypatch, demo, verified_catalog, ["땅콩"])

    assert record.pending["kind"] == "resolve_ingredients"
    assert all(
        "label_hash" not in check for item in record.pending["items"] for check in item["checks"]
    )
    answers = label_answers(record.pending)
    if not matching_proof:
        answers["items"][0]["proof_id"] = "different-proof"

    record = reply(answers)
    if matching_proof:
        assert record.pending["kind"] == "approve_plan"
    else:
        assert (record.status, record.result_status) == ("done", "held")
        assert record.result["reason"] == "needs_confirmation"


def test_demo_factory_uses_real_stock_video_tools(demo):
    job = ClaimedJob(str(uuid4()), str(uuid4()), "stock_video", 1, {"video_ids": [str(uuid4())]})
    assert isinstance(demo.tools_for_job(job), demo.StockVideoTools)
