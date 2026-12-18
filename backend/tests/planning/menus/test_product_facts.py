"""R3 reading R6 product source data (``product_facts``, #52 / plan 14:38 p.21)."""

import pytest
from conftest import all_labels, base_conditions

from app.planning.conditions import parse
from app.planning.menu_tools import R3MenuTools
from app.planning.planner import active_rows


def conditions(catalog, facts=None, **over):
    labels = all_labels(catalog)
    labels.pop("oil")  # the household has not checked the oil label yet
    over.setdefault("allergies", ["땅콩"])  # labels are read for what the family avoids
    cond = base_conditions(
        product_labels=labels,
        current_product_ids={iid: f"prod-{iid}" for iid in [*labels, "oil"]},
        **over,
    )
    if facts is not None:
        cond["product_facts"] = facts
    return cond


def fact(**over):
    return {
        "product_id": "prod-oil",
        "label_hash": "sha256:a",
        "allergy_numbers": [],
        "flagged_allergens": [],
        "unknown_components": [],
        **over,
    }


def recheck(catalog, cond):
    rows = active_rows(catalog.get("C001", 1), parse(cond, catalog))
    presence = [{"ingredient_id": r["ingredient_id"], "present": True} for r in rows]
    return R3MenuTools(catalog).recheck_plan("C001", 1, cond, presence)


def codes(result, key):
    return [e.get("code") or e.get("type") for e in result[key]]


def oil_check(result):
    return next(i for i in result["needs_confirmation"] if i["ingredient_id"] == "oil")


@pytest.mark.parametrize(
    ("numbers", "flags"),
    [([9], []), ([], ["shrimp"]), ([9], ["shrimp"])],
)
def test_printed_number_or_source_flag_blocks_a_registered_allergy(
    verified_catalog, numbers, flags
):
    """Union of numbers and flags (36 records miss a flag that the text shows)."""
    oil = fact(allergy_numbers=numbers, flagged_allergens=flags)
    result = recheck(
        verified_catalog, conditions(verified_catalog, {"oil": oil}, allergies=["새우"])
    )
    assert "allergen_hit" in codes(result, "issues")
    assert (
        R3MenuTools(verified_catalog).rank_menus(
            conditions(verified_catalog, {"oil": oil}, allergies=["새우"])
        )["candidates"]
        == []
    )


def test_clean_source_data_still_needs_the_parent_to_check_the_package(verified_catalog):
    result = recheck(verified_catalog, conditions(verified_catalog, {"oil": fact()}))
    assert not result["ok"] and result["issues"] == []
    item = oil_check(result)
    assert item["type"] == "label_unchecked"
    assert item["product_id"] == "prod-oil" and item["facts_doubts"] == []


@pytest.mark.parametrize(
    ("over", "doubts"),
    [
        ({"allergy_numbers": None}, ["allergy_numbers_missing"]),
        ({"allergy_numbers": [5], "flagged_allergens": []}, ["numbers_flags_disagree"]),
        ({"unknown_components": ["sfic:cd20"]}, ["unknown_components"]),
        ({"allergy_numbers": [25]}, ["allergy_number_unmapped"]),
        ({"flagged_allergens": ["perilla"]}, ["flag_unmapped"]),
    ],
)
def test_untrustworthy_source_data_is_a_reason_to_check_not_a_pass(verified_catalog, over, doubts):
    result = recheck(verified_catalog, conditions(verified_catalog, {"oil": fact(**over)}))
    assert not result["ok"]
    assert oil_check(result)["facts_doubts"] == doubts


def test_facts_for_another_product_are_not_applied_and_ask_again(verified_catalog):
    other = fact(product_id="prod-other-oil", allergy_numbers=[9], flagged_allergens=["shrimp"])
    result = recheck(
        verified_catalog, conditions(verified_catalog, {"oil": other}, allergies=["새우"])
    )
    assert "allergen_hit" not in codes(result, "issues")  # another product's data
    assert oil_check(result)["facts_doubts"] == ["facts_product_mismatch"]
    assert oil_check(result)["product_id"] == "prod-oil"


def test_saved_check_is_not_trusted_when_facts_point_at_another_product(verified_catalog):
    """CodeRabbit #72: the hash check was skipped and an old check passed."""
    cond = conditions(
        verified_catalog,
        {"oil": fact(product_id="prod-other-oil", label_hash="sha256:new")},
    )
    cond["product_labels"]["oil"] = {
        "status": "confirmed",
        "product_id": "prod-oil",
        "allergens": [],
        "label_hash": "sha256:old",
    }
    result = recheck(verified_catalog, cond)
    assert not result["ok"]
    assert oil_check(result)["facts_doubts"] == ["facts_product_mismatch"]


def test_confirmed_label_is_tied_to_the_label_content(verified_catalog):
    checked = {
        "status": "confirmed",
        "product_id": "prod-oil",
        "allergens": [],
        "label_hash": "sha256:a",
    }
    cond = conditions(verified_catalog, {"oil": fact()})
    cond["product_labels"]["oil"] = checked
    assert recheck(verified_catalog, cond)["ok"]
    # Same product ID, but the source label content changed: check again.
    changed = conditions(verified_catalog, {"oil": fact(label_hash="sha256:b")})
    changed["product_labels"]["oil"] = checked
    assert oil_check(recheck(verified_catalog, changed))["type"] == "label_unchecked"
    # A confirmed label without source facts keeps the earlier behaviour.
    plain = conditions(verified_catalog)
    plain["product_labels"]["oil"] = {k: v for k, v in checked.items() if k != "label_hash"}
    assert recheck(verified_catalog, plain)["ok"]


def test_parent_confirmation_keeps_the_proof_label_hash(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    cond = conditions(verified_catalog, {"oil": fact()})
    first = recheck(verified_catalog, cond)
    proof = {
        "ingredient_id": "oil",
        "product_id": "prod-oil",
        "status": "confirmed",
        "allergens": [],
        "label_hash": "sha256:a",
    }
    applied = tools.apply_ingredient_resolutions(
        cond,
        first,
        [
            {
                "ingredient_id": "oil",
                "resolution": "label_checked_ok",
                "basis": "product_label",
                "product_id": "prod-oil",
                "proof_id": "p1",
                "label_hash": "sha256:a",
            }
        ],
        current_product_ids=cond["current_product_ids"],
        label_proofs={"p1": proof},
    )
    assert applied["conditions"]["product_labels"]["oil"]["label_hash"] == "sha256:a"
    assert recheck(verified_catalog, applied["conditions"])["ok"]


@pytest.mark.parametrize(
    "bad",
    [
        ["oil"],
        {"oil": "prod-oil"},
        {"oil": fact(product_id="")},
        {"oil": fact(allergy_numbers="5,6")},
        {"oil": fact(allergy_numbers=["5"])},
        {"oil": fact(flagged_allergens="shrimp")},
        {"oil": fact(label_hash=1)},
    ],
)
def test_malformed_source_data_holds_the_plan(verified_catalog, bad):
    result = recheck(verified_catalog, conditions(verified_catalog, bad))
    assert "conditions_invalid" in codes(result, "issues")


def test_source_facts_on_a_non_processed_ingredient_still_need_a_checked_label(verified_catalog):
    """CodeRabbit #67: doubts must reach the parent whatever the master says."""
    cond = conditions(verified_catalog)
    cond["current_product_ids"]["onion"] = "prod-onion"
    cond["product_facts"] = {
        "onion": fact(product_id="prod-onion", unknown_components=["sfic:cd20"])
    }
    result = recheck(verified_catalog, cond)
    onion = next(i for i in result["needs_confirmation"] if i["ingredient_id"] == "onion")
    assert not result["ok"] and onion["facts_doubts"] == ["unknown_components"]
    cond["product_labels"]["onion"] = {
        "status": "confirmed",
        "product_id": "prod-onion",
        "allergens": [],
        "label_hash": "sha256:a",
    }
    cond["product_labels"]["oil"] = {
        "status": "confirmed",
        "product_id": "prod-oil",
        "allergens": [],
    }
    assert recheck(verified_catalog, cond)["ok"]


def test_answer_for_a_label_the_parent_did_not_see_is_rejected(verified_catalog):
    """CodeRabbit #72: parent saw H1, source changed to H2 before the answer."""
    tools = R3MenuTools(verified_catalog)
    cond = conditions(verified_catalog, {"oil": fact(label_hash="sha256:H2")})
    first = recheck(verified_catalog, cond)
    proof = {
        "ingredient_id": "oil",
        "product_id": "prod-oil",
        "status": "confirmed",
        "allergens": [],
        "label_hash": "sha256:H2",
    }
    answer = {
        "ingredient_id": "oil",
        "resolution": "label_checked_ok",
        "basis": "product_label",
        "product_id": "prod-oil",
        "proof_id": "p1",
    }
    kwargs = {"current_product_ids": cond["current_product_ids"], "label_proofs": {"p1": proof}}
    with pytest.raises(ValueError, match="label changed"):
        tools.apply_ingredient_resolutions(
            cond, first, [{**answer, "label_hash": "sha256:H1"}], **kwargs
        )
    ok = tools.apply_ingredient_resolutions(
        cond, first, [{**answer, "label_hash": "sha256:H2"}], **kwargs
    )
    assert recheck(verified_catalog, ok["conditions"])["ok"]


def test_answer_must_say_which_label_the_parent_saw_when_the_source_has_a_hash(verified_catalog):
    """CodeRabbit #72: until graph A forwards label_hash (#74), hold instead of
    recording the current proof (possibly H2) as the parent's check."""
    tools = R3MenuTools(verified_catalog)
    proof = {
        "ingredient_id": "oil",
        "product_id": "prod-oil",
        "status": "confirmed",
        "allergens": [],
        "label_hash": "sha256:H2",
    }
    answer = {
        "ingredient_id": "oil",
        "resolution": "label_checked_ok",
        "basis": "product_label",
        "product_id": "prod-oil",
        "proof_id": "p1",
    }
    with_hash = conditions(verified_catalog, {"oil": fact(label_hash="sha256:H2")})
    kwargs = {
        "current_product_ids": with_hash["current_product_ids"],
        "label_proofs": {"p1": proof},
    }
    with pytest.raises(ValueError, match="parent saw is required"):
        tools.apply_ingredient_resolutions(
            with_hash, recheck(verified_catalog, with_hash), [answer], **kwargs
        )
    without_hash = conditions(verified_catalog, {"oil": fact(label_hash=None)})
    with pytest.raises(ValueError, match="current product facts lack a label hash"):
        tools.apply_ingredient_resolutions(
            without_hash, recheck(verified_catalog, without_hash), [answer], **kwargs
        )
    # No source data for the product: the parent's package check is still accepted.
    no_source = conditions(verified_catalog)
    applied = tools.apply_ingredient_resolutions(
        no_source, recheck(verified_catalog, no_source), [answer], **kwargs
    )
    assert recheck(verified_catalog, applied["conditions"])["ok"]


def test_label_item_without_current_product_hides_facts_product(verified_catalog):
    # PR #187 review: facts for a product that is not the current one must not
    # be shown as the product to check, nor open label_checked_ok.
    cond = conditions(verified_catalog, {"oil": fact()})
    del cond["current_product_ids"]["oil"]
    item = oil_check(recheck(verified_catalog, cond))

    assert item["type"] == "label_unchecked"
    assert item["product_id"] is None
    assert item["allowed"] == ["exclude", "unresolved"]
    assert "facts_product_mismatch" in item["facts_doubts"]
