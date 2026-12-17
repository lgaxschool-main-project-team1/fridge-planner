"""Family exclusions must follow the ingredient across recipe spelling changes (#429)."""

import pytest
from conftest import base_conditions

from app.planning.catalog import load_catalog
from app.planning.conditions import parse
from app.planning.rules import check_combo


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(include_imported=True)


@pytest.mark.parametrize(
    "name, menus",
    [
        ("사과", "F0226"),
        ("유자청", "F0235"),
        ("브로콜리", "F0454 F0458 F0462 F0464 F0475 F0476 F0498 F0503 F0506 F0525 F0526 F0916"),
        ("래디시", "F0641 F0805 F0852 F0888 F1021"),
        ("크랜베리", "F0338 F0344 F0355"),
        ("간 돼지고기", "F0326"),
        ("흰후추", "F0378"),
        ("엔다이브", "F0791"),
        ("사과주스", "F0792"),
        ("디종 머스타드", "F0986"),
        ("레몬주스", "F3084"),
        ("딸기잼", "F3086"),
        ("빨강 파프리카", "F3286"),
        ("노랑 파프리카", "F3286"),
        ("토마토페이스트", "F0454"),
        ("돼지고기 목살", "F0237"),
        ("소고기 홍두깨살", "F0621"),
        ("불린 무청시래기", "F0701"),
    ],
)
def test_saved_exclusion_blocks_reviewed_recipes(catalog, name, menus):
    cond = parse(base_conditions(challenge=None, required_exclusions=[name]), catalog)
    assert not cond.unresolved_exclusions
    for menu in menus.split():
        issues, _ = check_combo(catalog.get(menu, 1), cond, catalog)
        assert any(issue["code"] == "allergen_hit" for issue in issues), menu


def test_exclusion_is_exact_and_accepts_saved_ids(catalog):
    for value in ("사과", "fs_1380d9145e", "굵게 다진 사과"):
        ids = catalog.exclusion_ids(value)
        assert {"fs_1380d9145e", "fs_1b447e31c9"} <= ids
        assert catalog.id_for_name("사과주스") not in ids
        assert "fs_26a98879be" not in ids


def test_family_filter_also_blocks_compound_ingredients(catalog):
    for name in ("양파", "파프리카", "표고버섯", "브로콜리", "사과", "오이"):
        cond = parse(base_conditions(required_exclusions=[name]), catalog)
        for iid, item in catalog.ingredients.items():
            if name in item["name"].replace(" ", ""):
                assert iid in cond.excluded_ids, item["name"]
    for value in ("양파", "onion"):
        cond = parse(base_conditions(required_exclusions=[value]), catalog)
        for variant in ("다진 양파", "양파가루", "채 썬 양파"):
            assert catalog.id_for_name(variant) in cond.excluded_ids
        assert catalog.id_for_name("대파") not in cond.excluded_ids
