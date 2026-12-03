import copy

import pytest
from conftest import base_conditions, make_catalog
from planning_helpers import confirmations, confirmed_conditions

from app.planning.catalog import CatalogError, evidence_problems
from app.planning.menu_tools import R3MenuTools

TIP = "아이 몫은 2cm 이하로 잘라 담는다"


def _no_split(combo):
    """C001 eaten together: no gochujang finish, one child tip instead of a split."""
    combo = copy.deepcopy(combo)
    combo["split"] = None
    combo["finishes"] = {"adult": [], "child": []}
    combo["child_tip"] = TIP
    del combo["verification"]["checklist"]["split_point_works"]
    return combo


def test_no_split_menu_is_verified_without_the_split_check(tmp_path, verified_catalog):
    combo = _no_split(verified_catalog.combos[0])
    assert evidence_problems(combo) == []
    catalog = make_catalog(tmp_path, [combo])
    tools = R3MenuTools(catalog)

    candidate = tools.rank_menus(confirmed_conditions(catalog))["candidates"][0]
    assert candidate["child_tip"] == TIP
    conditions = confirmed_conditions(catalog)
    final = tools.recheck_plan("C001", 1, conditions, confirmations(tools, conditions))
    assert final["ok"] and final["child_tip"] == TIP
    no_child = base_conditions(servings={"adults": 2, "children": 0})
    assert tools.rank_menus(no_child)["candidates"][0]["child_tip"] is None


def test_hidden_child_tip_drops_the_challenge_menu(tmp_path, verified_catalog):
    # The child's portion is described only by child_tip, so hiding there hides the bite.
    combo = {**_no_split(verified_catalog.combos[0]), "child_tip": "브로콜리를 갈아 섞어 담는다"}
    catalog = make_catalog(tmp_path, [combo])
    assert R3MenuTools(catalog).rank_menus(confirmed_conditions(catalog))["candidates"] == []


def test_split_menu_still_needs_the_split_check(verified_catalog):
    combo = copy.deepcopy(verified_catalog.combos[0])
    del combo["verification"]["checklist"]["split_point_works"]
    assert evidence_problems(combo) == ["checklist"]


@pytest.mark.parametrize(
    "broken",
    [
        {"child_tip": None},
        {"child_tip": "  "},
        {"finishes": {"adult": [{"no": 1, "text": "고추장을 넣는다", "minutes": 1}], "child": []}},
    ],
)
def test_no_split_menu_needs_a_tip_and_no_separate_finish(tmp_path, verified_catalog, broken):
    combo = {**_no_split(verified_catalog.combos[0]), **broken}
    with pytest.raises(CatalogError, match="no split"):
        make_catalog(tmp_path, [combo])
