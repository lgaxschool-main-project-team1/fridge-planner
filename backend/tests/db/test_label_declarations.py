"""#400 parent label declarations: family product IDs, proofs and the R3 approval path."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from conftest import base_conditions
from planning_helpers import confirmations

from app.db import label_declarations as decl
from app.planning.menu_tools import R3MenuTools

JOB = "00000000-0000-4000-8000-0000000000aa"
OTHER_JOB = "00000000-0000-4000-8000-0000000000bb"
HOUSEHOLD = "00000000-0000-4000-8000-0000000000cc"


def _answer(ingredient_id, product_id, proof_id=None):
    return {
        "ingredient_id": ingredient_id,
        "resolution": "label_checked_ok",
        "basis": "product_label",
        "product_id": product_id,
        "proof_id": proof_id or decl.family_proof_id(product_id),
    }


def test_family_product_id_round_trips_and_carries_the_profile_version():
    product = decl.family_product_id(JOB, "fs_0d02588b98", 7)
    assert product == f"family:{JOB}:fs_0d02588b98:p7"
    assert decl.parse_family_product_id(product) == (JOB, "fs_0d02588b98", 7)
    for broken in (None, "mock:soy_sauce", f"family:{JOB}:soy_sauce", "family:x:soy_sauce:p1"):
        assert decl.parse_family_product_id(broken) is None


def test_family_declarations_take_only_this_jobs_family_answers():
    answers = [
        _answer("soy_sauce", decl.family_product_id(JOB, "soy_sauce", 3)),
        _answer("oil", "mock:oil", "mock-proof:oil"),
        {"ingredient_id": "sugar", "resolution": "exclude"},
    ]
    assert decl.family_declarations(answers, job_id=JOB) == [("soy_sauce", 3)]


@pytest.mark.parametrize(
    "answer",
    [
        _answer("soy_sauce", decl.family_product_id(OTHER_JOB, "soy_sauce", 3)),
        _answer("soy_sauce", decl.family_product_id(JOB, "oil", 3)),
        _answer("soy_sauce", decl.family_product_id(JOB, "soy_sauce", 3), "family-proof:other"),
        _answer("soy_sauce", "family:not-an-id"),
    ],
)
def test_family_declarations_reject_a_proof_for_another_job_or_product(answer):
    with pytest.raises(ValueError):
        decl.family_declarations([answer], job_id=JOB)


def test_record_declarations_keeps_the_first_row():
    cursor = MagicMock()
    now = datetime(2026, 12, 15, 7)
    decl.record_declarations(
        cursor,
        household_id=HOUSEHOLD,
        job_id=JOB,
        actor_id="parent-1",
        declarations=[("soy_sauce", 3)],
        now=now,
    )
    sql, params = cursor.execute.call_args.args
    assert "ON DUPLICATE KEY UPDATE job_id = job_id" in sql
    assert params == (JOB, "soy_sauce", 3, HOUSEHOLD, "parent-1", now)


def _connection(profile_version, declared):
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = (profile_version,)
    cursor.fetchall.return_value = [(i,) for i in declared]
    return connection, cursor


def test_read_label_context_proves_only_declarations_at_the_current_profile_version():
    connection, cursor = _connection(5, ["soy_sauce"])
    cursor.fetchone.side_effect = AssertionError("Do not reread the profile version")
    ctx = decl.read_label_context(
        connection,
        household_id=HOUSEHOLD,
        job_id=JOB,
        ingredient_ids=["oil", "soy_sauce"],
        profile_version=4,
    )
    soy = decl.family_product_id(JOB, "soy_sauce", 4)
    assert ctx["current_product_ids"] == {
        "oil": decl.family_product_id(JOB, "oil", 4),
        "soy_sauce": soy,
    }
    assert ctx["product_facts"] == {}
    assert ctx["label_proofs"] == {
        decl.family_proof_id(soy): {
            "product_id": soy,
            "ingredient_id": "soy_sauce",
            "status": "confirmed",
            "allergens": [],
            "basis": "parent_declaration",
        }
    }
    # The query filters by job, household and the current profile version.
    params = cursor.execute.call_args_list[-1].args[1]
    assert params[:3] == (JOB, HOUSEHOLD, 4)


def _family_conditions(catalog, job_id, profile_version, **over):
    ids = sorted(catalog.ingredients)
    return base_conditions(
        current_product_ids={i: decl.family_product_id(job_id, i, profile_version) for i in ids},
        **over,
    )


def _label_items(result):
    return [item for item in result["needs_confirmation"] if item["type"] == "label_unchecked"]


def test_parent_declarations_open_approval_and_a_profile_change_closes_it(verified_catalog):
    """Production has no product data: family IDs + declarations must reach ok (#400)."""
    tools = R3MenuTools(verified_catalog)
    # A confirmed "none" household is never asked for labels (#424), so use one that avoids peanuts.
    conditions = _family_conditions(verified_catalog, JOB, 2, allergies=["땅콩"])
    checked = confirmations(tools, conditions)
    first = tools.recheck_plan("C001", 1, conditions, checked)
    labels = _label_items(first)
    assert labels, "C001 must ask for at least one label check"
    assert all("label_checked_ok" in item["allowed"] for item in labels)

    answers = [_answer(item["ingredient_id"], item["product_id"]) for item in labels]
    declared = decl.family_declarations(answers, job_id=JOB)
    proofs = {
        decl.family_proof_id(conditions["current_product_ids"][i]): {
            "product_id": conditions["current_product_ids"][i],
            "ingredient_id": i,
            "status": "confirmed",
            "allergens": [],
        }
        for i, _ in declared
    }
    applied = tools.apply_ingredient_resolutions(
        conditions,
        first,
        answers,
        current_product_ids=conditions["current_product_ids"],
        label_proofs=proofs,
    )
    second = tools.recheck_plan(
        "C001", 1, applied["conditions"], checked, recheck_count=applied["recheck_count"]
    )
    assert second["ok"] is True

    # A9: the profile changed after the parent checked. New IDs, old declarations.
    changed = {
        **applied["conditions"],
        "current_product_ids": _family_conditions(verified_catalog, JOB, 3, allergies=["땅콩"])[
            "current_product_ids"
        ],
    }
    final = tools.recheck_plan("C001", 1, changed, checked, recheck_count=1)
    assert final["ok"] is False


def test_family_ids_never_clear_an_unknown_allergy(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    known = _family_conditions(verified_catalog, JOB, 2)
    checked = confirmations(tools, known)
    unknown = {
        **known,
        "allergy_status": "unknown",
        "unknown_allergy_members": {"soybean": ["아이1"]},
    }
    result = tools.recheck_plan("C001", 1, unknown, checked)
    assert result["needs_confirmation"]
    assert all("label_checked_ok" not in item["allowed"] for item in result["needs_confirmation"])


@pytest.mark.parametrize("forged", [False, True])
def test_ingredient_still_to_buy_cannot_be_label_confirmed(verified_catalog, forged):
    """#429: no package exists yet, so a parent cannot confirm its label."""
    tools = R3MenuTools(verified_catalog)
    conditions = _family_conditions(verified_catalog, JOB, 2, allergies=["땅콩"])
    ids = conditions["current_product_ids"]
    checked = confirmations(tools, conditions)
    at_home = tools.recheck_plan("C001", 1, conditions, checked)
    target = _label_items(at_home)[0]["ingredient_id"]
    assert all("label_checked_ok" in item["allowed"] for item in _label_items(at_home))

    presence = [
        {**row, "present": False} if row["ingredient_id"] == target else row for row in checked
    ]
    result = tools.recheck_plan("C001", 1, conditions, presence)
    items = {item["ingredient_id"]: item for item in _label_items(result)}
    assert items[target]["allowed"] == ["exclude", "unresolved"]
    assert items[target]["to_buy"] is True
    assert all(
        "label_checked_ok" in item["allowed"] and "to_buy" not in item
        for ingredient_id, item in items.items()
        if ingredient_id != target
    )

    proofs = {
        decl.family_proof_id(ids[i]): {
            "product_id": ids[i],
            "ingredient_id": i,
            "status": "confirmed",
            "allergens": [],
        }
        for i in items
    }
    answers = [_answer(i, ids[i]) for i in items if forged or i != target]
    if forged:
        # An answer to a wait saved before this rule must not pass either.
        with pytest.raises(ValueError):
            tools.apply_ingredient_resolutions(
                conditions, result, answers, current_product_ids=ids, label_proofs=proofs
            )
        return
    applied = tools.apply_ingredient_resolutions(
        conditions, result, answers, current_product_ids=ids, label_proofs=proofs
    )
    assert applied["unresolved_ingredient_ids"] == [target]
    final = tools.recheck_plan("C001", 1, applied["conditions"], presence, recheck_count=1)
    assert final["ok"] is False
