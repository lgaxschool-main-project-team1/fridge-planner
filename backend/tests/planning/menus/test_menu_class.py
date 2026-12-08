"""Menu facts (#316): role, cuisine and vegetable form, as list fields and filters."""

import copy
import json

import pytest
from conftest import base_conditions, make_catalog
from test_menu_list import reviewed

from app.planning import catalog as catalog_module
from app.planning import menu_class
from app.planning.catalog import CatalogError, content_hash
from app.planning.menu_class import attach_menu_classes
from app.planning.menu_tools import R3MenuTools


def _record(combo, **over):
    return {
        "combo_id": combo["combo_id"],
        "version": combo["version"],
        "content_sha256": content_hash(combo),
        "method": "ai_estimate",
        "model": "model",
        "date": "2026-12-08",
        "role": "main",
        "role_evidence": "백반집에서 닭볶음으로 판다",
        "cuisine": "한식",
        "vegetables": [
            {"ingredient_id": "zucchini", "form": "cut", "position": "mixed", "step": 1}
        ],
        "stock_only_ids": ["onion"],
        **over,
    }


def _classified(seed, **over):
    combos = reviewed(seed.combos[:2])
    records = [_record(combos[0], **over)]
    attach_menu_classes(combos, records, {("C001", 1): content_hash(combos[0])})
    return combos


def test_list_shows_and_filters_the_facts(tmp_path, seed):
    tools = R3MenuTools(make_catalog(tmp_path, _classified(seed)))
    conditions = base_conditions(challenge=None)

    items = {i["menu_id"]: i for i in tools.menu_list(conditions)["items"]}
    assert (items["C001"]["role"], items["C001"]["cuisine"]) == ("main", "한식")
    assert items["C002"]["role"] is None  # not classified
    assert [i["menu_id"] for i in tools.menu_list(conditions, role="main")["items"]] == ["C001"]
    assert tools.menu_list(conditions, role="side")["status"] == "not_found"
    assert tools.menu_list(conditions, cuisine="한식")["total"] == 1
    for bad in ({"role": "dessert"}, {"cuisine": "멕시코"}):
        with pytest.raises(ValueError):
            tools.menu_list(conditions, **bad)


def test_detail_shows_how_each_vegetable_goes_in(tmp_path, seed):
    tools = R3MenuTools(make_catalog(tmp_path, _classified(seed)))
    detail = tools.reviewed_menu_detail(base_conditions(challenge=None), "C001")
    forms = {i["ingredient_id"]: i["vegetable_form"] for i in detail["ingredients"]}
    assert forms["zucchini"] == {"form": "cut", "position": "mixed", "step": 1}
    assert forms["onion"] == {"stock_only": True}
    assert forms["chicken_thigh"] is None


def test_changed_content_ignores_the_record(seed):
    combos = reviewed(seed.combos[:1])
    attach_menu_classes(combos, [_record(combos[0])], {("C001", 1): "sha256:other"})
    assert "menu_class" not in combos[0]


@pytest.mark.parametrize(
    "broken",
    [
        {"reviewed_by": "R3"},
        {"method": "ai_dual_review"},
        {"role": "dessert"},
        {"cuisine": None},
        {"vegetables": [{"ingredient_id": "zucchini", "form": "sliced", "position": "mixed"}]},
        {"stock_only_ids": ["tomato"]},
    ],
)
def test_incomplete_or_person_records_stop_loading(seed, broken):
    combo = copy.deepcopy(seed.combos[0])
    with pytest.raises(CatalogError, match="menu_class"):
        attach_menu_classes([combo], [_record(combo, **broken)], {("C001", 1): content_hash(combo)})


def test_shipped_records_match_the_menus_they_read():
    """A stale record would be ignored silently: fail here instead."""
    records = json.loads(menu_class.MENU_CLASS.read_text("utf-8"))
    raw = json.loads(catalog_module.IMPORTED[0].read_text("utf-8"))
    hashes = {(c["combo_id"], c["version"]): content_hash(c) for c in raw}
    for record in records:
        key = (record["combo_id"], record["version"])
        assert hashes.get(key) == record["content_sha256"], key
    catalog_module.load_catalog(include_imported=True)
