"""The #125 demo factory lives in infra/ and is mounted into the demo Worker."""

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer
from app.jobs.worker_claim import ClaimedJob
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
            }
            for item in pending["items"]
        ]
    }


def test_demo_proofs_let_the_dinner_plan_reach_approval(monkeypatch, demo, verified_catalog):
    record, reply = run_to_resolve(monkeypatch, demo, verified_catalog, [])
    assert record.pending["kind"] == "resolve_ingredients"
    assert {item["ingredient_id"] for item in record.pending["items"]} <= set(
        demo.MOCK_PRODUCT_ALLERGENS
    )
    # The screen shows which product to check (#186), so the app can answer with it.
    for item in record.pending["items"]:
        label = next(c for c in item["checks"] if c["type"] == "label_unchecked")
        assert label["product_id"] == f"mock:{item['ingredient_id']}"

    record = reply(label_answers(record.pending))
    assert record.pending["kind"] == "approve_plan"

    record = reply({"approved": True})
    assert (record.status, record.result_status) == ("done", "approved")


def test_default_factory_still_holds_without_proofs(monkeypatch, demo, verified_catalog):
    record, reply = run_to_resolve(monkeypatch, tools_factory, verified_catalog, [])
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
    allergies = []
    record, reply = run_to_resolve(monkeypatch, demo, verified_catalog, allergies)
    assert record.pending["kind"] == "resolve_ingredients"

    allergies.append("밀")
    record = reply(label_answers(record.pending))

    assert (record.status, record.result_status) == ("done", "held")
    assert record.result["reason"] == "no_safe_menu"


def test_mock_proofs_cover_every_processed_ingredient_of_the_demo_menu(demo):
    catalog = tools_factory.load_catalog()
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
