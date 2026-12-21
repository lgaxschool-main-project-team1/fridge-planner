"""Basic home dishes converted from the 농정원 recipe Open API (#417)."""

import json
import re

import pytest

from app.planning.catalog import IMPORTED_HOME, is_data_reviewed, load_catalog
from app.planning.child_split import child_split_status, in_spicy_net
from app.planning.display_fixes import SAME_INGREDIENTS

SPICY = re.compile(r"고춧가루|고추장|김치|김칫국물|카레|칠리|홍고추|청고추|풋고추|청양고추|실고추")


@pytest.fixture(scope="module")
def home():
    catalog = load_catalog(include_imported=True)
    return [c for c in catalog.combos if c["combo_id"].startswith("M")]


def test_every_home_dish_is_reviewed_classified_and_credits_its_source(home):
    assert {"김치찌개", "된장찌개", "미역국", "시금치된장국", "두부국", "불고기", "갈비찜"} <= {
        c["name"] for c in home
    }
    assert {c["combo_id"] for c in home} == {
        c["combo_id"] for c in json.loads(IMPORTED_HOME[0].read_text("utf-8"))
    }
    for combo in home:
        assert is_data_reviewed(combo), combo["combo_id"]
        assert combo["menu_class"]["course"] in ("main", "side")
        assert "농림수산식품교육문화정보원 레시피" in [s["name"] for s in combo["guide"]["sources"]]


def test_a_new_spicy_ingredient_never_reaches_a_child_unreviewed(home):
    """신김치 or 굵은고춧가루 missing from ingredient_heat.json would read as 'together'."""
    for combo in home:
        rows = [r["name"] for r in combo["ingredients"] if r["role"] in ("common", "child_finish")]
        if any(SPICY.search(n) for n in rows):
            assert in_spicy_net(combo), (combo["combo_id"], rows)
            if child_split_status(combo) == "together":
                assert combo["child_split_review"]["outcome"] == "together"


def test_gochujang_spoon_over_the_school_limit_waits(home):
    """Both use 1.5작은술 for 4; 농진청 더덕생채 고추장 8g(1작은술) makes it 3g each, over 2g.
    Both are offered only as their reviewed split (version 2; M00001 reviewed 12/20)."""
    status = {c["combo_id"]: child_split_status(c) for c in home}
    assert (status["M00001"], status["M00495"]) == ("split", "split")
    catalog = load_catalog(include_imported=True)
    assert {child_split_status(catalog.get(cid, 1)) for cid in ("M00001", "M00495")} == {"pending"}


def test_blanched_green_beans_go_into_the_pan(home):
    """The source (농정원 328) blanches 껍질콩 in step 3 and never uses it."""
    menu = next(c for c in home if c["combo_id"] == "M00328")
    assert "데친 껍질콩" in menu["common_steps"][3]["text"]
    assert "데친 껍질콩" in menu["guide"]["steps"]["common"][3]["text"]


def test_a_home_dish_reuses_the_id_of_the_same_food():
    """Same name, kind and allergens under a second ID hid registered stock (#481 review)."""
    catalog = load_catalog(include_imported=True)
    ids = {}
    for iid, item in catalog.ingredients.items():
        key = ("".join(item["name"].split()), item["processed"], *sorted(item["allergens"]))
        ids.setdefault(key, []).append(iid)
    assert not [v for v in ids.values() if len(v) > 1 and any(i.startswith("hr_") for i in v)]
    stored = {i["ingredient_id"] for i in json.loads(IMPORTED_HOME[1].read_text("utf-8"))}
    for old, kept in SAME_INGREDIENTS.items():
        assert old in stored and old not in catalog.ingredients
        assert kept in catalog.ingredients
    # 떡국 finds the 쇠고기육수 a family registered before the home dishes came.
    rows = [r["ingredient_id"] for r in catalog.get("M00169", 1)["ingredients"]]
    assert "fs_e5e6b1d5ed" in rows
    assert len(rows) == len(set(rows))


def test_packaged_products_carry_the_allergens_of_the_same_kind(home):
    """Unknown brands take the union of the catalogued kind, never a narrower list."""
    kinds = {
        "프랑크소시지": {"대두", "밀", "알류"},
        "카레": {"대두", "밀", "우유"},
        "맛선생": {"대두", "밀", "쇠고기", "우유"},
        "순창콩된장": {"대두", "밀"},
    }
    seen = set()
    for combo in home:
        for row in combo["ingredients"]:
            for name, codes in kinds.items():
                if row["name"].endswith(name):
                    seen.add(name)
                    assert codes <= set(row["allergens"]), (combo["combo_id"], row["name"])
    assert seen == set(kinds)


def test_amounts_missing_from_the_source_cite_a_public_recipe_or_stay_open(home):
    basis = json.loads(
        IMPORTED_HOME[0].with_name("imports").joinpath("mafra_amount_basis.json").read_text("utf-8")
    )
    assert all(w["records"] >= 2 and w["examples"] for w in basis["unit_weights"].values())
    menus = {c["combo_id"]: c for c in home}
    for item in basis["amounts_not_in_source"]:
        row = next(r for r in menus[item["combo_id"]]["ingredients"] if r["name"] == item["name"])
        # 적당량 left by the source is now filled from public-recipe medians (recipe_amounts.json).
        assert item["basis"] and (row["amount"] == item["amount"] or row.get("amount_basis"))
