"""ONEEAT_DINNER_REVIEWED_MENUS: which menus dinner recommendation may offer (PM, 12/11).

Off (default) keeps the #239 rule: latest ``verified`` menus only. On also offers
main-course menus with a complete team data review. Nothing is marked cooked.
"""

import copy

from conftest import base_conditions, make_catalog
from test_menu_list import REVIEW

from app.planning import catalog as catalog_module
from app.planning.catalog import load_catalog, offerable_menus
from app.planning.menu_tools import R3MenuTools


def _menus(seed, *, course="main", review=True):
    combos = []
    for combo in copy.deepcopy(list(seed.combos)):
        combo["menu_class"] = {**(combo.get("menu_class") or {}), "course": course}
        if review:
            combo["data_review"] = copy.deepcopy(REVIEW)
        combos.append(combo)
    return combos


def _ids(result):
    return {item["menu_id"] for item in result["candidates"]}


def test_switch_off_keeps_verified_only(tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))

    result = R3MenuTools(catalog, reviewed_menus=False).rank_menus(base_conditions(challenge=None))

    assert result["candidates"] == []


def test_switch_on_offers_data_reviewed_main_menus(tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))

    result = R3MenuTools(catalog, reviewed_menus=True).rank_menus(base_conditions(challenge=None))

    assert result["candidates"]
    assert _ids(result) <= {c["combo_id"] for c in seed.combos}
    # The pool changes; the one-call ranking and the three-candidate cap do not.
    assert len(result["candidates"]) <= 3


def test_switch_on_still_applies_allergy_filters(tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))
    tools = R3MenuTools(catalog, reviewed_menus=True)

    unknown = tools.rank_menus(base_conditions(challenge=None, allergy_status="unknown"))
    allergic = tools.rank_menus(base_conditions(challenge=None, allergies=["대두", "밀"]))

    # Unknown allergy status never becomes "none"; soy·wheat (soy sauce) stay excluded.
    assert not unknown["candidates"] or all(
        item.get("needs_confirmation") for item in unknown["candidates"]
    )
    for item in allergic["candidates"]:
        combo = catalog.get(item["menu_id"], item["version"])
        assert not {"대두", "밀"} & set(combo["allergens"]["contains"])
    # Seed menus all use soy sauce (대두·밀), so the allergy reaches the rejections.
    assert allergic["rejected"]


def test_side_and_unreviewed_menus_are_never_offered(tmp_path, seed):
    (tmp_path / "s").mkdir()
    (tmp_path / "u").mkdir()
    sides = make_catalog(tmp_path / "s", _menus(seed, course="side"))
    unreviewed = make_catalog(tmp_path / "u", _menus(seed, review=False))

    assert offerable_menus(sides, reviewed=True) == []
    assert offerable_menus(unreviewed, reviewed=True) == []


def test_verified_menus_stay_offered_in_both_modes(verified_catalog):
    for reviewed in (False, True):
        ids = {c["combo_id"] for c in offerable_menus(verified_catalog, reviewed=reviewed)}
        assert "C001" in ids


def test_switch_is_read_from_the_environment(monkeypatch, tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))

    monkeypatch.delenv("ONEEAT_DINNER_REVIEWED_MENUS", raising=False)
    assert R3MenuTools(catalog).reviewed_menus is False
    for value in ("on", " ON "):
        monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", value)
        assert R3MenuTools(catalog).reviewed_menus is True
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "true")
    assert catalog_module.dinner_reviewed_menus_enabled() is False


def test_production_catalog_pool(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    wide = catalog_module.load_dinner_catalog()
    offered = offerable_menus(wide, reviewed=True)

    assert offered
    assert all(c["status"] == "verified" or c["menu_class"]["course"] == "main" for c in offered)
    assert any(c["combo_id"].startswith("F") for c in offered)

    monkeypatch.delenv("ONEEAT_DINNER_REVIEWED_MENUS")
    seed_only = catalog_module.load_dinner_catalog()
    assert not any(c["combo_id"].startswith("F") for c in seed_only.combos)
    assert all(c["status"] == "verified" for c in offerable_menus(seed_only, reviewed=False))
    assert len(load_catalog().combos) == len(seed_only.combos)
