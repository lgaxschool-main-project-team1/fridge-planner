"""R3 building blocks: allergens, conditions, amounts/shortage and catalog loading.

Shared safety rules are in test_rules.py; menu-first tools in test_oneit_contract.py.
"""

import copy
import json

import pytest
from conftest import base_conditions, make_catalog

from app.planning import allergens
from app.planning.catalog import DATA_DIR, CatalogError, load_catalog
from app.planning.conditions import parse
from app.planning.planner import active_rows
from app.planning.quantities import merge_amounts, shortage


def codes(result, key):
    return [e["code"] for e in result[key]]


def test_allergen_aliases_normalize_to_codes():
    assert allergens.normalize("난류") == "egg"
    assert allergens.normalize("소고기") == "beef"
    assert allergens.normalize("대두") == "soybean"
    assert len(allergens.ALLERGENS) == 22
    with pytest.raises(allergens.UnknownAllergen):
        allergens.normalize("참깨")


def test_shellfish_parent_and_child_rules():
    assert allergens.hits({"oyster"}, {"shellfish"}) == {"oyster"}
    # Avoiding oyster blocks an ingredient labelled only as generic shellfish.
    assert allergens.hits({"shellfish"}, {"oyster"}) == {"oyster"}
    assert allergens.hits({"abalone"}, {"oyster"}) == frozenset()
    assert allergens.hits({"shellfish"}, iter(["oyster"])) == {"oyster"}


def test_catalog_rejects_duplicate_ingredient_master_id(tmp_path):
    master = json.loads((DATA_DIR / "ingredients.json").read_text("utf-8"))
    path = tmp_path / "ingredients.json"
    path.write_text(json.dumps([*master, {**master[0], "allergens": []}]), "utf-8")
    with pytest.raises(CatalogError, match=master[0]["ingredient_id"]):
        load_catalog(ingredients_path=path)


def test_catalog_checks_ranges_and_checklist_shape(tmp_path, verified_catalog):
    combo = copy.deepcopy(verified_catalog.combos[0])
    combo["ingredients"][0]["amount"]["adult"] = {"min": 20, "max": 10}
    with pytest.raises(CatalogError, match="min.*max"):
        make_catalog(tmp_path, [combo])
    combo = copy.deepcopy(verified_catalog.combos[0])
    combo["verification"]["checklist"] = True
    with pytest.raises(CatalogError, match="checklist"):
        make_catalog(tmp_path, [combo])


@pytest.mark.parametrize("field", ["allergies", "required_exclusions"])
def test_explicit_null_is_not_an_empty_family_list(seed, field):
    assert field in parse(base_conditions(**{field: None}), seed).invalid_fields
    assert field not in parse(base_conditions(**{field: []}), seed).invalid_fields


@pytest.mark.parametrize("invalid_value", [True, -1, float("inf"), float("nan")])
def test_bad_stock_values_stay_unconfirmed(seed, invalid_value):
    ingredient = {"ingredient_id": "onion", "name": "양파", "unit": "g", "min": 1, "max": 2}
    stock = [{"ingredient_id": "onion", "unit": "g", "value": invalid_value, "confirmed": True}]
    assert shortage([ingredient], stock, seed)["items"][0]["status"] == "quantity_unknown"


def test_conditions_keep_what_cannot_be_interpreted(seed):
    cond = parse(
        {
            "allergies": ["대두", "모름"],
            "required_exclusions": ["배추김치", "땅콩버터", "peanut"],
            "product_labels": {
                "soy_sauce": {"status": "confirmed"},  # no product_id / allergens
                "oil": {"status": "confirmed", "product_id": "p1", "allergens": []},
            },
        },
        seed,
    )
    assert cond.avoid == {"soybean", "peanut"}
    assert cond.excluded_ids == {"kimchi"}  # Korean name resolved to the master id
    assert cond.unresolved_allergies == ("모름",)
    assert cond.unresolved_exclusions == ("땅콩버터",)
    assert cond.allergy_status == "missing"
    assert set(cond.labels) == {"oil"}


def test_amounts_scale_per_person_and_fixed_per_batch(seed):
    cond = parse(base_conditions(), seed)
    rows = {
        r["ingredient_id"]: r
        for r in merge_amounts(active_rows(seed.get("C001", 1), cond), cond.servings)
    }
    assert (rows["chicken_thigh"]["min"], rows["chicken_thigh"]["max"]) == (290, 370)
    assert (rows["soy_sauce"]["min"], rows["soy_sauce"]["max"]) == (2, 3)  # per batch
    assert "carrot" not in rows and rows["broccoli"]["min"] == 10


def _row(iid, unit, lo, optional=False):
    return {
        "ingredient_id": iid,
        "name": iid,
        "unit": unit,
        "min": lo,
        "max": lo,
        "optional": optional,
    }


def test_shortage_statuses_never_convert_units(seed):
    rows = [
        _row("chicken_thigh", "g", 290),
        _row("onion", "g", 100),
        _row("zucchini", "g", 100),
        _row("carrot", "g", 10),
        _row("broccoli", "g", 10),
        _row("salt", "꼬집", 1),
        _row("kimchi", "g", 30, optional=True),
    ]
    inventory = [
        {"ingredient_id": "chicken_thigh", "value": 300, "unit": "g", "confirmed": True},
        {"ingredient_id": "onion", "value": 60, "unit": "g", "confirmed": True},
        {"ingredient_id": "onion", "value": 30, "unit": "g", "confirmed": True},
        {"ingredient_id": "zucchini", "value": 1, "unit": "ea", "confirmed": True},
        {"name": "당근", "value": None, "unit": None, "confirmed": False},
    ]
    result = shortage(rows, inventory, seed)
    status = {r["ingredient_id"]: r["status"] for r in result["items"]}
    assert status == {
        "chicken_thigh": "enough",
        "onion": "short",  # 60 + 30 summed per unit
        "zucchini": "quantity_unknown",  # ea vs g: no conversion
        "carrot": "quantity_unknown",  # unknown is not 0
        "broccoli": "missing",
        "salt": "pantry_assumed",
        "kimchi": "optional_missing",  # "있으면" ingredient: not a purchase
    }
    assert result["to_buy"] == ["broccoli", "onion"]
    assert next(r for r in result["items"] if r["ingredient_id"] == "onion")["short_by"] == 10


def test_purchase_count_is_by_ingredient_not_by_unit_row(seed):
    rows = [_row("onion", "g", 100), _row("onion", "ea", 1)]
    assert shortage(rows, [], seed)["to_buy"] == ["onion"]


def test_verified_without_evidence_fails_to_load(tmp_path, seed):
    combos = [copy.deepcopy(c) for c in seed.combos]
    combos[0]["status"] = "verified"  # no cooking evidence
    with pytest.raises(CatalogError, match="C001"):
        make_catalog(tmp_path, combos)


@pytest.mark.parametrize(
    "break_it",
    [
        lambda c: c.update(ingredients=[i for i in c["ingredients"] if i["name"] != "브로콜리"]),
        lambda c: c["verification"].update(cooked_by=True),
        lambda c: c["verification"].update(cooked_by=[]),
        lambda c: c["verification"].update(cooked_by=["R3", "unknown"]),
        lambda c: c["verification"].update(photo_keys=[True]),
        lambda c: c["verification"].update(cooked_on=None),
    ],
)
def test_catalog_rejects_broken_verified_combinations(tmp_path, verified_catalog, break_it):
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    break_it(combos[0])
    with pytest.raises(CatalogError):
        make_catalog(tmp_path, combos)
