"""Team data review (데이터 검수) is recorded apart from cooking (verified), #125/#239.

Field names are an R3 draft until the R2·R3·R6 contract; the production filter
still offers ``verified`` menus only.
"""

import copy
import datetime as dt

import pytest
from conftest import base_conditions, make_catalog

from app.planning.catalog import (
    DATA_REVIEW_CHECKLIST,
    CatalogError,
    data_review_problems,
    is_data_reviewed,
)
from app.planning.menu_tools import R3MenuTools

REVIEW = {
    "reviewed_by": "R3",
    "cross_checked_by": "R5",
    "reviewed_on": "2026-12-03",
    "checklist": {item: True for item in DATA_REVIEW_CHECKLIST},
}


def reviewed(combo, **over):
    combo = copy.deepcopy(combo)
    combo["data_review"] = {**copy.deepcopy(REVIEW), **over}
    return combo


def test_complete_review_passes(seed):
    combo = reviewed(seed.combos[0])
    assert data_review_problems(combo) == []
    assert is_data_reviewed(combo)


def test_no_record_means_not_reviewed(seed):
    combo = copy.deepcopy(seed.combos[0])
    assert data_review_problems(combo) == ["missing"]
    assert not is_data_reviewed(combo)


@pytest.mark.parametrize("item", DATA_REVIEW_CHECKLIST)
@pytest.mark.parametrize("value", [False, None])
def test_every_checklist_item_is_required(seed, item, value):
    checklist = {**REVIEW["checklist"], item: value}
    assert data_review_problems(reviewed(seed.combos[0], checklist=checklist)) == ["checklist"]


@pytest.mark.parametrize(
    ("over", "problem"),
    [
        ({"reviewed_by": "R9"}, "reviewed_by"),
        ({"reviewed_by": []}, "reviewed_by"),
        ({"cross_checked_by": {}}, "cross_checked_by"),
        ({"reviewed_by": "R5", "cross_checked_by": "R5"}, "cross_checked_by"),  # no self-check
        ({"cross_checked_by": "R3"}, "cross_checked_by"),
        ({"cross_checked_by": "R1"}, "cross_checked_by"),  # only R5 or R2 cross-check
        ({"cross_checked_by": None}, "cross_checked_by"),
        ({"reviewed_on": "12/03"}, "reviewed_on"),
        ({"reviewed_on": str(dt.date.today() + dt.timedelta(days=1))}, "reviewed_on_future"),
    ],
)
def test_reviewer_and_date_rules(seed, over, problem):
    assert data_review_problems(reviewed(seed.combos[0], **over)) == [problem]


def test_awareness_item_only_for_menus_with_a_challenge(seed):
    combo = copy.deepcopy(seed.combos[0])
    combo["challenge_slot"]["options"] = []
    combo["ingredients"] = [i for i in combo["ingredients"] if i["role"] != "challenge"]
    checklist = {k: True for k in DATA_REVIEW_CHECKLIST if k != "challenge_awareness_ok"}
    assert data_review_problems(reviewed(combo, checklist=checklist)) == []


def test_half_filled_review_fails_loading(tmp_path, seed):
    combo = reviewed(seed.combos[0], cross_checked_by="R3")
    with pytest.raises(CatalogError, match="data_review"):
        make_catalog(tmp_path, [combo])


def test_new_version_needs_its_own_review(tmp_path, seed):
    v1 = reviewed(seed.combos[0])
    v2 = {**copy.deepcopy(seed.combos[0]), "version": 2}
    catalog = make_catalog(tmp_path, [v1, v2])
    assert is_data_reviewed(catalog.get(v1["combo_id"], 1))
    assert not is_data_reviewed(catalog.get(v1["combo_id"], 2))


def test_data_review_alone_does_not_open_production(tmp_path, seed):
    # Not cooked (candidate/testing): still hidden until the contract changes the filter.
    catalog = make_catalog(tmp_path, [reviewed(c) for c in seed.combos])
    assert R3MenuTools(catalog).rank_menus(base_conditions())["candidates"] == []


def test_review_record_does_not_change_verified_candidates(tmp_path, verified_catalog):
    before = R3MenuTools(verified_catalog).rank_menus(base_conditions())
    combos = [reviewed(verified_catalog.combos[0]), *verified_catalog.combos[1:]]
    after = R3MenuTools(make_catalog(tmp_path, combos)).rank_menus(base_conditions())
    assert after == before


# ---- AI review (#254 option 1) ----------------------------------------------------
CHECKS = {item: True for item in DATA_REVIEW_CHECKLIST}
AI_REVIEW = {
    "method": "ai_dual_review",
    "requested_by": "R3",
    "reviewed_on": "2026-12-04",
    "passes": [
        {"direction": "source_to_converted", "model": "claude-opus-5-5", "checklist": CHECKS},
        {"direction": "converted_to_source", "model": "gpt-6.2-sol", "checklist": CHECKS},
    ],
    "invariants_ok": True,
}


def ai_reviewed(combo, **over):
    combo = copy.deepcopy(combo)
    combo["data_review"] = {**copy.deepcopy(AI_REVIEW), **over}
    return combo


def test_complete_ai_review_passes(seed):
    assert data_review_problems(ai_reviewed(seed.combos[0])) == []


def one_pass(direction="converted_to_source", model="gpt-6.2-sol", checklist=CHECKS):
    return {"direction": direction, "model": model, "checklist": checklist}


@pytest.mark.parametrize(
    ("over", "problem"),
    [
        ({"reviewed_by": "R3"}, "human_fields"),  # an AI record never reads as human review
        ({"cross_checked_by": "R5"}, "human_fields"),
        ({"requested_by": "claude-opus-5-5"}, "requested_by"),
        ({"requested_by": None}, "requested_by"),
        ({"passes": [AI_REVIEW["passes"][0]]}, "passes"),  # one pass is not a dual review
        ({"passes": [AI_REVIEW["passes"][0]] * 2}, "passes"),  # both in the same direction
        ({"passes": [AI_REVIEW["passes"][0], one_pass(model="R5")]}, "passes"),  # person as model
        ({"passes": [AI_REVIEW["passes"][0], one_pass(model=" ")]}, "passes"),
        ({"passes": "two"}, "passes"),
        (
            {
                "passes": [
                    AI_REVIEW["passes"][0],
                    one_pass(checklist={**CHECKS, "allergens_mapped": False}),
                ]
            },
            "checklist",
        ),
        ({"invariants_ok": False}, "invariants_ok"),
        ({"method": "single_ai"}, "method"),
        ({"reviewed_on": str(dt.date.today() + dt.timedelta(days=1))}, "reviewed_on_future"),
    ],
)
def test_ai_review_rules(seed, over, problem):
    assert data_review_problems(ai_reviewed(seed.combos[0], **over)) == [problem]


def test_incomplete_ai_review_fails_loading(tmp_path, seed):
    with pytest.raises(CatalogError, match="data_review"):
        make_catalog(tmp_path, [ai_reviewed(seed.combos[0], invariants_ok=False)])


def test_ai_review_never_promotes_to_verified(tmp_path, seed):
    catalog = make_catalog(tmp_path, [ai_reviewed(c) for c in seed.combos])
    assert all(c["status"] != "verified" for c in catalog.combos)
    assert R3MenuTools(catalog).rank_menus(base_conditions())["candidates"] == []
