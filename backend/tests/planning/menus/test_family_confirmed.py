"""#386 PM decision: 일반 추천 only with this family's valid confirmation."""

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


def flags(candidates):
    return {c["menu_id"]: c["family_confirmed"] for c in candidates}


def test_a_confirmed_menu_outside_the_first_three_comes_first(catalog):
    conditions = confirmed_conditions(catalog, challenge=None)
    before = ranked(catalog, conditions)
    assert before and not any(flags(before).values())

    later = ranked(catalog, conditions, shown_menu_ids=[c["menu_id"] for c in before])[0]
    records = {later["menu_id"]: later["version"]}
    after = ranked(catalog, {**conditions, "confirmed_menus": records})

    assert [c["menu_id"] for c in after] == [later["menu_id"], *(c["menu_id"] for c in before[:2])]
    assert [c["family_confirmed"] for c in after] == [True, False, False]


def test_old_menu_version_open_check_or_bad_record_is_not_confirmed(catalog):
    conditions = confirmed_conditions(catalog, challenge=None)
    first = ranked(catalog, conditions)[0]
    menu_id, version = first["menu_id"], first["version"]

    for records in ({menu_id: version + 1}, {}, None, [menu_id]):
        found = ranked(catalog, {**conditions, "confirmed_menus": records})
        assert flags(found)[menu_id] is False

    # The record is valid, but a product label is open again today.
    unlabelled = {**conditions, "confirmed_menus": {menu_id: version}, "product_labels": {}}
    found = ranked(catalog, unlabelled)
    assert found and not any(flags(found).values())


def test_a_recent_confirmed_menu_still_only_fills_empty_places(catalog):
    conditions = confirmed_conditions(catalog, challenge=None)
    first = ranked(catalog, conditions)[0]
    records = {first["menu_id"]: first["version"]}

    found = ranked(
        catalog, {**conditions, "confirmed_menus": records}, recent_menu_ids=[first["menu_id"]]
    )
    assert len(found) == 3 and first["menu_id"] not in flags(found)


def test_saved_candidates_are_marked_again_from_current_records(catalog):
    conditions = confirmed_conditions(catalog, challenge=None)
    first = ranked(catalog, conditions)[0]
    records = {first["menu_id"]: first["version"]}
    saved = ranked(catalog, {**conditions, "confirmed_menus": records})
    assert saved[0]["family_confirmed"] is True

    kept = R3MenuTools(catalog).recheck_candidates(conditions, saved)["candidates"]
    assert len(kept) == 3 and not any(flags(kept).values())


def test_confirmed_favorites_keep_the_new_menu_place(catalog):
    # #392 R6 review: three confirmed favorites must not push the new menu out.
    conditions = confirmed_conditions(catalog, challenge=None)
    every = ranked(catalog, conditions)
    every += ranked(catalog, conditions, shown_menu_ids=[c["menu_id"] for c in every])
    favorites, new = [c["menu_id"] for c in every[:3]], every[3]["menu_id"]
    records = {c["menu_id"]: c["version"] for c in every[:3]}

    found = ranked(catalog, {**conditions, "confirmed_menus": records}, favorite_menu_ids=favorites)
    assert [c["menu_id"] for c in found] == [*favorites[:2], new]
    assert [c["family_confirmed"] for c in found] == [True, True, False]


def test_a_confirmed_new_menu_comes_before_an_unconfirmed_one(catalog):
    conditions = confirmed_conditions(catalog, challenge=None)
    first, second, third = ranked(catalog, conditions)
    records = {third["menu_id"]: third["version"]}
    found = ranked(catalog, {**conditions, "confirmed_menus": records})
    assert [c["menu_id"] for c in found] == [third["menu_id"], first["menu_id"], second["menu_id"]]
