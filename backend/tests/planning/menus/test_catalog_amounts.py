"""Source-based amounts are applied to the served catalog."""

import json
import re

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
    assert unresolved == {(item["combo_id"], item["row"]) for item in data["unresolved"]}
    assert applied == {
        (menu_id, int(index)) for menu_id, rows in data["amounts"].items() for index in rows
    }


def test_pork_ribs_have_measured_seasonings_and_water(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    combo = load_dinner_catalog().get("M00240", 1)
    rows = {row["name"]: row for row in combo["ingredients"]}
    for name, unit in {
        "참기름": "ml",
        "후춧가루": "g",
        "깨소금": "g",
        "식용유": "ml",
        "물": "ml",
    }.items():
        assert rows[name]["amount"]["unit"] == unit
        assert rows[name]["amount_basis"]


def test_subunit_amounts_show_the_number_and_unit():
    assert household_reading("후춧가루", "g", 0.5, 0.5) == "한 꼬집 (0.5g)"
    assert household_reading("참기름", "ml", 0.5, 0.5) == "0.5ml"


def test_pork_ramen_counts_each_quantified_water_addition(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    combo = load_dinner_catalog().get("F0309", 1)
    (row,) = (row for row in combo["ingredients"] if row["name"] == "물")
    assert row["amount"] == {"unit": "ml", "fixed": {"min": 900, "max": 900}}
    assert row["amount_basis"].startswith("step:")
