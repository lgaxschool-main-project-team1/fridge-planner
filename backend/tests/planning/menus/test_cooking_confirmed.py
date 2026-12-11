"""#375 follow-up: dinner candidates say whether the team cooked the menu."""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmed_conditions

from app.planning.menu_tools import R3MenuTools


@pytest.fixture
def catalog(tmp_path, seed):
    combos = [copy.deepcopy(c) for c in seed.combos]
    for combo in combos:
        if combo["combo_id"] == "C001":
            combo["status"] = "verified"
            combo["verification"] = dict(VERIFIED_EVIDENCE)
            combo["time"]["measured"] = True
    return make_catalog(tmp_path, combos)


def test_ranked_and_rechecked_candidates_carry_cooking_confirmed(catalog):
    tools = R3MenuTools(catalog)
    conditions = confirmed_conditions(catalog)

    ranked = tools.rank_menus(conditions)["candidates"]
    assert [(c["menu_id"], c["cooking_confirmed"]) for c in ranked] == [("C001", True)]

    # A saved candidate from before #375 has no field; the recheck adds it from the menu.
    saved = [{k: v for k, v in ranked[0].items() if k != "cooking_confirmed"}]
    kept = tools.recheck_candidates(conditions, saved)["candidates"]
    assert [c["cooking_confirmed"] for c in kept] == [True]
