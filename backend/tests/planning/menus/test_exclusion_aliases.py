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
        ("식용유", "F1073"),
        ("열무", "F0386"),
        ("소금", "F0585"),
        ("새송이버섯", "F0396"),
        ("백일송이", "F0396"),
        ("고추장", "F3773"),
        ("배추", "F0257 F0462 F0909 F1072"),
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


@pytest.mark.parametrize(
    "name,variants",
    [
        ("무", "무우 무말랭이 불린무말랭이 조선무 쌈무"),
        ("후추", "후춧가루 흰후춧가루 백후춧가루"),
        ("카레 가루(순한맛)", "카레가루 커리가루 커리파우더"),
        ("양송이버섯", "양송이"),
        ("셀러리", "샐러리"),
        ("소고기 등심", "쇠고기등심 소등심"),
        ("양배추", "적채"),
        ("적양배추", "적채"),
        ("새송이버섯", "새송이 미니새송이"),
        ("닭다리살", "닭다릿살"),
        ("주키니", "쥬키니호박 돼지호박"),
        ("양파", "레드어니언"),
        ("적양파", "레드어니언"),
        ("표고버섯", "표고"),
        ("느타리버섯", "느타리"),
        ("팽이버섯", "팽이"),
        ("배추", "배춧잎 김치 묵은지 백김치"),
        ("소금", "천일염"),
        ("돼지고기 앞다리살", "돼지고기전지"),
        ("루콜라", "루꼴라"),
        ("비타민채", "비타민"),
        ("머위", "머윗대"),
        ("대추방울토마토", "방울토마토"),
        ("대파", "파 다진파 실파 쪽파"),
        ("쪽파", "파 다진파 실파 대파"),
        ("배추김치", "김치 묵은지 백김치"),
        ("식용유", "튀김기름 콩기름"),
        ("진간장", "간장 저염간장 국간장"),
        ("국간장", "간장 저염간장 진간장"),
    ],
)
def test_reviewed_family_variants(catalog, name, variants):
    ids = catalog.family_exclusion_ids(name)
    names = {catalog.ingredients[i]["name"].replace(" ", "") for i in ids}
    assert set(variants.split()) <= names


@pytest.mark.parametrize(
    "name,unrelated",
    [
        ("무", "무염버터 무가당두유 율무 무화과 무가당아보카도마요네즈"),
        ("물", "콩나물 참나물"),
        ("대파", "양파 파인애플"),
        ("송이버섯", "새송이버섯 양송이버섯"),
    ],
)
def test_unrelated_names_are_kept(catalog, name, unrelated):
    ids = catalog.family_exclusion_ids(name)
    assert ids
    assert not any(
        catalog.ingredients[i]["name"].replace(" ", "") in unrelated.split() for i in ids
    )


def test_radish_keeps_reviewed_menus_and_label_checks(catalog):
    cond = parse(base_conditions(challenge=None, required_exclusions=["무"]), catalog)
    for menu in ("F0028", "F3266"):
        issues, confirm = check_combo(catalog.get(menu, 1), cond, catalog)
        assert not any(i["code"] == "allergen_hit" for i in issues)
        assert any(i["code"] == "label_unconfirmed" for i in confirm)
