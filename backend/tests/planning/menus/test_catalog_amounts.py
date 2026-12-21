"""Source-based amounts are applied to the served catalog."""

import json
import re
from decimal import Decimal

from app.planning.catalog import DATA_DIR, load_dinner_catalog
from app.planning.measures import household_reading


def test_catalog_amounts_match_the_generated_data(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    catalog = load_dinner_catalog()
    data = json.loads((DATA_DIR / "recipe_amounts.json").read_text("utf-8"))
    schema = json.loads((DATA_DIR / "combo.schema.json").read_text("utf-8"))
    basis_pattern = schema["properties"]["ingredients"]["items"]["properties"]["amount_basis"]
    unresolved, applied = set(), set()
    for combo in catalog.combos:
        drops = set(data["drops"].get(combo["combo_id"], ()))
        kept = [i for i in range(len(combo["ingredients"]) + len(drops)) if i not in drops]
        for index, row in zip(kept, combo["ingredients"], strict=False):
            key = (combo["combo_id"], index)
            if row["amount"]["unit"] == "적당량":
                unresolved.add(key)
            if "amount_basis" in row:
                applied.add(key)
                expected = data["amounts"][key[0]][str(index)]
                assert row["amount"] == expected["amount"]
                assert row["amount_basis"] == expected["amount_basis"]
                assert re.fullmatch(basis_pattern["pattern"], row["amount_basis"])
                assert row["amount"]["unit"] in {"g", "ml"}
                limits = row["amount"]["fixed"]
                assert 0 < limits["min"] == limits["max"]
    # To-taste seasonings (소금·후추·참기름·깨) also keep 적당량 on purpose: name only on screen.
    assert {(item["combo_id"], item["row"]) for item in data["unresolved"]} <= unresolved
    assert applied == {
        (menu_id, int(index)) for menu_id, rows in data["amounts"].items() for index in rows
    }


def test_pork_ribs_have_measured_seasonings_and_water(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    combo = load_dinner_catalog().get("M00240", 1)
    rows = {row["name"]: row for row in combo["ingredients"]}
    for name, unit in {"식용유": "ml", "물": "ml"}.items():
        assert rows[name]["amount"]["unit"] == unit
        assert rows[name]["amount_basis"]
    for name in ("참기름", "후춧가루", "깨소금"):  # to taste: the list shows the name only
        assert rows[name]["amount"]["unit"] == "적당량"
        assert household_reading(name, "적당량", None, None) == ""


def test_subunit_amounts_show_the_number_and_unit():
    assert household_reading("후춧가루", "g", 0.5, 0.5) == "한 꼬집 (0.5g)"
    assert household_reading("참기름", "ml", 0.5, 0.5) == "0.5ml"


def test_pork_ramen_counts_each_quantified_water_addition(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    combo = load_dinner_catalog().get("F0309", 1)
    (row,) = (row for row in combo["ingredients"] if row["name"] == "물")
    assert row["amount"] == {"unit": "ml", "fixed": {"min": 900, "max": 900}}
    assert row["amount_basis"].startswith("step:")


def test_estimated_amounts_are_not_deducted_from_stock():
    """#517 review: an amount filled from public-recipe medians is never an exact stock use."""
    from app.planning.quantities import exact_recipe_stock_amounts

    row = {"ingredient_id": "onion", "unit": "g", "need_min": 30, "need_max": 30}
    assert exact_recipe_stock_amounts([row]) == {"onion": (Decimal("30"), "g")}
    assert exact_recipe_stock_amounts([{**row, "estimated": True}]) == {}


def test_an_estimated_side_amount_keeps_the_merged_row_out_of_stock():
    from app.planning.quantities import combine_dinner_ingredients

    def item(amount, **extra):
        return {
            "ingredient_id": "ing_x",
            "name": "x",
            "unit": "g",
            "need_min": amount,
            "need_max": amount,
            "to_buy": False,
            **extra,
        }

    rows, _ = combine_dinner_ingredients([item(100), item(30, estimated=True)])
    assert rows[0]["estimated"] is True


def test_batter_and_rice_water_follow_the_usual_ratio(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    catalog = load_dinner_catalog()
    for combo_id, ml, use in (("M00108", 600, "반죽"), ("M00190", 600, "밥물")):
        water = next(r for r in catalog.get(combo_id, 1)["ingredients"] if r["name"] == "물")
        assert water["amount"]["unit"] == "ml"
        assert use in water["amount_basis"]


def test_every_name_only_row_is_explained_in_the_steps(monkeypatch):
    # #517: a seasoning or garnish shown without an amount must still be told how to use.
    from app.planning.catalog import _mentioned

    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    missing = []
    for combo in load_dinner_catalog().combos:
        steps = [*combo["common_steps"], *(s for v in combo["finishes"].values() for s in v)]
        text = "".join(step["text"] for step in steps).replace(" ", "")
        missing += [
            (combo["combo_id"], row["name"])
            for row in combo["ingredients"]
            if row["amount"].get("unit") == "적당량" and not _mentioned(row["name"], text)
        ]
    assert missing == []


def test_no_served_step_says_to_taste_amount(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    said = []
    for combo in load_dinner_catalog().combos:
        steps = [*combo["common_steps"], *(s for v in combo["finishes"].values() for s in v)]
        guide = [g for v in (combo.get("guide") or {}).get("steps", {}).values() for g in v]
        said += [combo["combo_id"] for s in [*steps, *guide] if "적당량" in s["text"]]
    assert said == []


def test_the_child_share_never_gets_pepper(monkeypatch):
    # #517: steps the child eats (shared and its own) name pepper only as "어른 몫".
    import re

    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    pepper = re.compile("후추|후춧")
    leaks = []
    for combo in load_dinner_catalog().combos:
        if "child" not in combo["finishes"]:
            continue
        guide = (combo.get("guide") or {}).get("steps", {})
        for scope in ("common", "child"):
            rows = combo["common_steps"] if scope == "common" else combo["finishes"]["child"]
            for step in [*rows, *guide.get(scope, [])]:
                for sentence in re.split(r"(?<=[.])\s+", step["text"]):
                    shared_adult = scope == "common" and "어른 몫" in sentence
                    if pepper.search(sentence) and not shared_adult:
                        leaks.append((combo["combo_id"], scope, sentence))
    assert leaks == []


def test_a_weighed_liquid_reads_in_ml():
    from app.planning.measures import household_reading

    assert household_reading("저염간장", "g", 30, 30) == "약 2큰술 (30ml)"
    assert household_reading("설탕", "g", 10, 10) == "약 2작은술 (10g)"


def test_sauce_steps_name_what_goes_in(monkeypatch):
    # #517: the source's groups ("고기 밑간 설탕(1.5g) / ...") come back into the steps.
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    menus = {c["combo_id"]: c for c in load_dinner_catalog().combos}
    steps = " ".join(s["text"] for s in menus["F0252"]["common_steps"])
    assert "고기 밑간(설탕, 저염간장, 배, 양파)에" in steps
    assert "소스1은 발사믹식초, 매실청, 올리브유, 소스2는 마요네즈, 연겨자" in steps
    fish = menus["F0255"]
    rows = [*fish["common_steps"], *(s for v in fish["finishes"].values() for s in v)]
    sauce = " ".join(s["text"] for s in rows)
    assert "녹말가루를 제외한 소스(마늘," in sauce  # held back, so not listed


def test_group_labels_and_pepper_note_fit_the_step(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    menus = {(c["combo_id"], c["version"]): c for c in load_dinner_catalog().combos}
    # The source's 소스 group is the yogurt sauce, not the 간장소스 the step also names.
    assert "간장소스(" not in menus[("F0489", 2)]["common_steps"][3]["text"]
    # The note joins a 해요체 step in 해요체, and a step left without a full stop gets one.
    assert menus[("F0519", 2)]["finishes"]["adult"][-1]["text"].endswith(
        "요. 후춧가루를 조금 뿌려요."
    )
    run_on = re.compile(r"[가-힣] 어른 몫에는|요\.[^.]* 조금 뿌린다\.$")
    for menu in menus.values():
        for step in [*menu["common_steps"], *(s for v in menu["finishes"].values() for s in v)]:
            if run_on.search(step["text"]):
                assert run_on.search(step.get("source_text", "")), step["text"]


def test_a_listed_pepper_is_told_and_only_to_the_adult_share(monkeypatch):
    """#517: a step rewrite must not drop the pepper row's instruction or hand it to the child."""
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    pep = re.compile("후추|후춧")
    adult_only = re.compile(r"어른 ?몫(?:에는|만|에만|용|의|은| 소스| 반죽| 양념)|어른용")
    for menu in load_dinner_catalog().combos:
        if "child" not in menu["finishes"] or not any(
            pep.search(r["name"]) for r in menu["ingredients"]
        ):
            continue
        plain = {"common": menu["common_steps"], **menu["finishes"]}
        for view in (plain, (menu.get("guide") or {}).get("steps", {})):
            if not view:
                continue
            said = " ".join(s["text"] for rows in view.values() for s in rows)
            assert pep.search(said), menu["combo_id"]
            for scope in ("common", "child"):
                for step in view.get(scope, []):
                    for sentence in re.split(r"(?<=[.!?])\s+", step["text"]):
                        if pep.search(sentence):
                            assert adult_only.search(sentence), (menu["combo_id"], sentence)


def test_a_liquid_in_grams_reads_in_ml_before_a_particle_too():
    from app.planning.catalog import _liquid_ml

    said = _liquid_ml("국물 50g을 덜어 참기름 3g으로 무친다. 물(70g)과 소금 2g을 넣는다.")
    assert said == "국물 50ml를 덜어 참기름 3ml로 무친다. 물(70ml)과 소금 2g을 넣는다."
    assert _liquid_ml("물 300g에 넣는다.") == "물 300ml에 넣는다."
