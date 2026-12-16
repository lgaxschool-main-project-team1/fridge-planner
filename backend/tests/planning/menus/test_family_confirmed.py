"""확인 필요 후보 only for risky or unclear items; everything else is 일반 추천."""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmed_conditions

from app.planning.menu_tools import R3MenuTools


@pytest.fixture
def catalog(tmp_path, seed):
    combos = [copy.deepcopy(c) for c in seed.combos]
    for combo in combos:
        combo["status"] = "verified"
        combo["verification"] = dict(VERIFIED_EVIDENCE)
        combo["time"]["measured"] = True
    return make_catalog(tmp_path, combos)


def ranked(catalog, conditions, **kw):
    return R3MenuTools(catalog).rank_menus(conditions, **kw)["candidates"]


def test_a_menu_with_no_open_check_is_a_normal_recommendation_without_records(catalog):
    found = ranked(catalog, confirmed_conditions(catalog, challenge=None))
    assert found and all(c["family_confirmed"] for c in found)
    assert not any(c["needs_confirmation"] for c in found)


def test_an_open_check_still_marks_the_menu_for_confirmation(catalog):
    conditions = confirmed_conditions(catalog, challenge=None, allergies=["땅콩"])
    found = ranked(catalog, {**conditions, "product_labels": {}})
    assert found and not any(c["family_confirmed"] for c in found)
    assert all(c["needs_confirmation"] for c in found)
