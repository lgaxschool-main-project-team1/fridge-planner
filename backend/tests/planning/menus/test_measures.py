"""Kitchen wording for gram amounts (display only, 식품안전나라 1큰술 = 15g 기준)."""

import pytest

from app.planning.measures import household_reading


@pytest.mark.parametrize(
    ("name", "low", "high", "shown"),
    [
        ("포도씨유", 12, 12, "약 2작은술 반 (12g)"),
        ("간장", 30, 30, "약 2큰술 (30g)"),
        ("설탕", 7.4, 7.4, "약 1작은술 반 (7.4g)"),
        ("후춧가루", 0.27, 0.27, "한 꼬집 (0.27g)"),
        ("소금", 1.24, 1.24, "한 꼬집 (1.24g)"),
        ("소금", 1.25, 1.25, "약 반 작은술 (1.25g)"),  # ¼작은술 boundary rounds up
        ("소금", 0.04, 0.04, "한 꼬집 (0.04g)"),
        ("다진 마늘", 5, 10, "약 1작은술~2작은술 (5g~10g)"),
        ("참기름", 1, 5, "약간~약 1작은술 (1g~5g)"),  # liquid: no pinch
        ("설탕", 1, 5, "한 꼬집~약 1작은술 (1g~5g)"),
        ("물", 300, 300, "300ml"),
        ("멸치육수", 250, 500, "250~500ml"),
        ("우유", 200, 200, "약 200ml"),
        ("우유", 60, 60, "약 4큰술 (60g)"),  # ml only above 4큰술
        ("감자전분", 15, 15, "약 1큰술 (15g)"),
    ],
)
def test_seasonings_read_in_spoons_and_water_in_ml(name, low, high, shown):
    assert household_reading(name, "g", low, high) == shown


@pytest.mark.parametrize(
    ("name", "unit", "low", "high"),
    [
        ("양파", "g", 12, 12),  # count food: no basis per piece
        ("마늘", "g", 10, 10),  # whole cloves, not minced
        ("청경채", "g", 20, 20),  # ends in 채, not 청
        ("당근", "g", 20, 20),
        ("식용유", "g", 90, 90),  # more than 4큰술: grams read better
        ("간장", "큰술", 1, 1),  # already a kitchen unit
    ],
)
def test_other_amounts_stay_as_they_are(name, unit, low, high):
    assert household_reading(name, unit, low, high) is None


def test_menu_detail_carries_the_reading_next_to_unchanged_amounts(seed, monkeypatch):
    from conftest import base_conditions

    from app.planning import menu_tools
    from app.planning.menu_tools import R3MenuTools

    monkeypatch.setattr(menu_tools, "is_data_reviewed", lambda combo: True)
    detail = R3MenuTools(seed).reviewed_menu_detail(base_conditions(challenge=None), "C001")
    for row in detail["ingredients"]:
        amount = row["amount"] or {}
        expected = household_reading(row["name"], row["unit"], amount.get("min"), amount.get("max"))
        assert row["display_amount"] == expected


def test_source_counts_and_spoons_survive_household_scaling():
    from app.planning.catalog import load_catalog
    from app.planning.quantities import merge_amounts

    combo = next(c for c in load_catalog(include_imported=True).combos if c["combo_id"] == "F0028")
    rows = merge_amounts(
        combo["ingredients"], {"adults": 2, "children": 1}, combo["recipe_servings"], combo=combo
    )
    by_name = {row["name"]: row for row in rows}
    for name, unit, count in (("칵테일새우", "마리", 13), ("달걀", "개", 2)):
        row = by_name[name]
        assert (row["unit"], row["min"], row["max"]) == (unit, count, count)
    assert by_name["설탕"]["reading"] == "약 2작은술 반 (12.5g)"
    assert by_name["연두부"]["min"] == 187.5
    assert by_name["연두부"]["reading"] == "약 2모 (187.5g)"
    assert by_name["시금치"]["reading"] == "약 8줄기 (25g)"
    assert household_reading("소금", "적당량", None, None) == "적당량"
    assert household_reading("양파", "개", 0.5, 0.5) == "반 개"


@pytest.mark.parametrize(
    "title,name,expected",
    [
        ("계란볶음밥", "계란", ("개", 2)),
        ("계란볶음밥", "달걀물", ("g", 75)),
        ("초코머핀", "달걀", ("g", 75)),
        ("두부조림", "두부", ("g", 75)),
    ],
)
def test_only_whole_cooking_eggs_get_count_fallback(title, name, expected):
    from app.planning.quantities import merge_amounts

    rows = [
        {
            "name": name,
            "ingredient_id": "test",
            "role": "common",
            "amount": {"unit": "g", "fixed": {"min": 75, "max": 75}},
        }
    ]
    combo = {"name": title, "combo_id": "test", "ingredients": rows}
    (row,) = merge_amounts(rows, {"adults": 1, "children": 0}, 1, combo=combo)
    assert (row["unit"], row["min"]) == expected


def test_menu_merge_only_converts_compatible_units():
    from app.planning.quantities import combine_dinner_ingredients, exact_recipe_stock_amounts

    def item(name, unit, value):
        return dict(
            name=name, ingredient_id=name, unit=unit, need_min=value, need_max=value, to_buy=False
        )

    rows, conflicts = combine_dinner_ingredients(
        [
            item("간장", "큰술", 1),
            item("간장", "작은술", 2),
            item("물", "ml", 40),
            item("물", "g", 50),
            item("새우", "마리", 13),
            item("양파", "g", 20),
            item("양파", "개", 1),
        ]
    )
    assert conflicts == ["양파"]
    assert [(r["unit"], r["need_min"]) for r in rows[:2]] == [("작은술", 5), ("ml", 90)]
    assert exact_recipe_stock_amounts(rows[:3]) == {"새우": (13, "개")}
    rows, conflicts = combine_dinner_ingredients([item("물", "g", 20), item("물", "적당량", None)])
    assert not conflicts and rows[0]["need_min"] is None
    assert not exact_recipe_stock_amounts(rows)
    # Buying any part keeps the merged row on the shopping list and out of the deduction.
    rows, _ = combine_dinner_ingredients(
        [item("물", "ml", 40), {**item("물", "g", 50), "to_buy": True}]
    )
    assert rows[0]["to_buy"] and not exact_recipe_stock_amounts(rows)


def test_stock_count_matches_animals_but_not_packs(seed):
    from app.planning.quantities import shortage

    recipe = [{"ingredient_id": "shrimp", "name": "새우", "unit": "마리", "min": 13, "max": 13}]
    stock = [{"ingredient_id": "shrimp", "unit": "개", "quantity": 10, "confirmed": True}]
    result = shortage(recipe, stock, seed)["items"][0]
    assert (result["status"], result["short_by"]) == ("short", 3)
    stock[0]["unit"] = "팩"
    assert shortage(recipe, stock, seed)["items"][0]["status"] == "quantity_unknown"
    assert household_reading("밀가루", "g", 30, 30) is None


def test_voice_measures_match_device_speech():
    from app.tools.recipe_tts import spoken_text

    assert spoken_text("설탕 2큰술 반, 간장 1½작은술, 양파 1/4개, 두부 ½모, 달걀 2개") == (
        "설탕 두 큰술 반, 간장 한 작은술 반, 양파 사분의 일 개, 두부 반 모, 달걀 두 개"
    )
    assert spoken_text("12개월, 1.5개, 100g") == "12개월, 1.5개, 100g"
