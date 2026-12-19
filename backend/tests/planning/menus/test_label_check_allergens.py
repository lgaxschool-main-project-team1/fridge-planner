"""Label-check caution (#257 follow-up): an ingredient whose products may contain an
allergen (국간장→밀) names it at the label check. Filtering does not change."""

import copy
import json

import pytest
from conftest import VERIFIED_EVIDENCE, all_labels, base_conditions, make_catalog

from app.planning import menu_tools, rules
from app.planning.catalog import DATA_DIR, CatalogError, load_catalog
from app.planning.conditions import parse
from app.planning.menu_tools import R3MenuTools
from app.planning.planner import active_rows

MENU = "C003"  # seed menu with 국간장


@pytest.fixture
def catalog(tmp_path, seed):
    combos = [copy.deepcopy(c) for c in seed.combos]
    combo = next(c for c in combos if c["combo_id"] == MENU)
    combo["status"] = "verified"
    combo["verification"] = dict(VERIFIED_EVIDENCE)
    combo["time"]["measured"] = True
    return make_catalog(tmp_path, combos)


def conditions(catalog, **over):
    labels = all_labels(catalog)
    labels.pop("soup_soy_sauce")  # not checked yet
    over.setdefault("allergies", ["땅콩"])  # labels are read for what the family avoids
    return base_conditions(product_labels=labels, **over)


def test_label_check_names_allergens_some_products_contain(catalog):
    _, confirm = rules.check_combo(
        catalog.get(MENU, 1), parse(conditions(catalog, allergies=["밀"]), catalog), catalog
    )
    labels = [e for e in confirm if e["code"] == "label_unconfirmed"]
    assert [e["target"]["ingredient_id"] for e in labels] == ["soup_soy_sauce"]
    assert labels[0]["target"]["check_allergens"] == ["밀"]
    assert "성분표에서 밀 확인" in labels[0]["message"]


def test_caution_does_not_filter(catalog):
    # Same allergy filter as before (#257): the parent's label decides, not the caution.
    issues, _ = rules.check_combo(
        catalog.get(MENU, 1), parse(conditions(catalog, allergies=["밀"]), catalog), catalog
    )
    assert "allergen_hit" not in [e["code"] for e in issues]


def test_ingredient_without_caution_has_no_field(catalog):
    labels = all_labels(catalog)
    labels.pop("soup_soy_sauce")
    labels.pop("oil")
    _, confirm = rules.check_combo(
        catalog.get("C001", 1),
        parse(base_conditions(product_labels=labels, allergies=["땅콩"]), catalog),
        catalog,
    )
    oil = next(e for e in confirm if e["target"].get("ingredient_id") == "oil")
    assert "check_allergens" not in oil["target"]


def test_a8_label_row_carries_the_caution(catalog):
    cond = conditions(catalog)
    rows = active_rows(catalog.get(MENU, 1), parse(cond, catalog))
    presence = [{"ingredient_id": r["ingredient_id"], "present": True} for r in rows]
    result = R3MenuTools(catalog).recheck_plan(MENU, 1, cond, presence)
    soy = next(i for i in result["needs_confirmation"] if i["ingredient_id"] == "soup_soy_sauce")
    assert soy["type"] == "label_unchecked" and soy["check_allergens"] == ["밀"]


def test_detail_shows_the_caution_only_on_label_rows(catalog, monkeypatch):
    monkeypatch.setattr(menu_tools, "is_data_reviewed", lambda combo: True)
    detail = R3MenuTools(catalog).reviewed_menu_detail(conditions(catalog), MENU)
    by_id = {r["ingredient_id"]: r for r in detail["ingredients"]}
    assert "soup_soy_sauce" in detail["product_check_ids"]
    assert by_id["soup_soy_sauce"]["allergen_ingredients"] is None
    assert by_id["soup_soy_sauce"]["check_allergens"] == ["밀"]
    assert all(r["check_allergens"] == [] for i, r in by_id.items() if i != "soup_soy_sauce")


def test_mixed_products_name_the_familys_own_allergies():
    catalog = load_catalog(include_imported=True)
    ids = {item["name"]: iid for iid, item in catalog.ingredients.items()}
    # 육수 has no known allergen; a beef family must still be told to look for 쇠고기.
    assert catalog.label_look_for(ids["육수"], {"beef"}) == ["쇠고기"]
    assert catalog.label_look_for(ids["굴소스"], {"shrimp"}) == ["새우"]
    assert catalog.label_look_for("not_in_the_master", {"milk"}) == ["우유"]
    for plain in ("양파", "소금", "국물용 멸치", "맛살조개", "레드치커리"):
        assert catalog.label_look_for(ids[plain], {"beef"}) == [], plain


def test_known_allergens_of_a_product_exclude_the_menu():
    catalog = load_catalog(include_imported=True)
    menus = [
        m
        for m in catalog.published(("candidate", "testing", "verified"))
        if any(i["name"] == "굴소스" for i in m["ingredients"])
    ]
    assert menus
    for allergy in ("굴", "조개류", "대두", "밀"):
        cond = parse(base_conditions(allergies=[allergy]), catalog)
        for menu in menus:
            issues, _ = rules.check_combo(menu, cond, catalog)
            assert "allergen_hit" in [e["code"] for e in issues], (allergy, menu["combo_id"])


@pytest.mark.parametrize("value", [["밀오타"], "밀", [1]])
def test_catalog_rejects_unsupported_caution_names(tmp_path, value):
    # #277 review: a typo fails at load, not when a label-check row is built.
    master = json.loads((DATA_DIR / "ingredients.json").read_text("utf-8"))
    soy = next(i for i in master if i["ingredient_id"] == "soup_soy_sauce")
    soy["label_check_allergens"] = value
    path = tmp_path / "ingredients.json"
    path.write_text(json.dumps(master, ensure_ascii=False), "utf-8")
    with pytest.raises(CatalogError, match="soup_soy_sauce"):
        load_catalog(ingredients_path=path)
