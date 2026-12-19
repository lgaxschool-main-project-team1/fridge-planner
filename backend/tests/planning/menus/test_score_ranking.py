"""#247 food-group and variety score ranking, and parent-requested refresh (기획서 13·33·34쪽)."""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmed_conditions

from app.planning.menu_tools import SCORE_VERSION, R3MenuTools


@pytest.fixture
def tools(tmp_path, seed):
    """Every seed menu verified, so ranking has ten menus to order."""
    combos = [copy.deepcopy(c) for c in seed.combos]
    for combo in combos:
        combo["status"] = "verified"
        combo["verification"] = dict(VERIFIED_EVIDENCE)
        combo["time"]["measured"] = True
    return R3MenuTools(make_catalog(tmp_path, combos))


def rank(tools, conditions, **kwargs):
    """The #247 score is opt-in: callers pass the version they store in the job."""
    return tools.rank_menus(conditions, score_version=SCORE_VERSION, **kwargs)


def cond(tools, **over):
    return confirmed_conditions(tools.catalog, **{"challenge": None, **over})


def ids(result):
    return [c["menu_id"] for c in result["candidates"]]


def score(result, menu_id):
    return next(c["score"] for c in result["candidates"] if c["menu_id"] == menu_id)


def every(tools, conditions, **kwargs):
    """Walk the refresh pages so every eligible menu's score can be checked."""
    shown, candidates = [], []
    while True:
        result = rank(tools, conditions, shown_menu_ids=shown, **kwargs)
        if not result["candidates"]:
            return {**result, "candidates": candidates}
        candidates += result["candidates"]
        shown += ids(result)


def test_score_adds_up_instead_of_one_rule_winning(tools):
    # Among fallback candidates the missing 곡류 outweighs C007's older dinner.
    result = rank(
        tools,
        cond(tools),
        recent_menu_ids=["C001", "C002", "C003", "C007"],
        food_group_counts={"단백질": 6, "채소": 3},
        shown_menu_ids=["C004", "C005", "C006", "C008", "C009", "C010"],
    )
    assert ids(result)[0] == "C007"
    terms = score(result, "C007")["terms"]
    assert terms["food_group_week"] > 0 and terms["recent"] < 0


def test_recent_penalty_is_larger_for_closer_dinners(tools):
    result = every(tools, cond(tools), recent_menu_ids=["C001", "C002", "C009"])
    recent = {c["menu_id"]: c["score"]["terms"]["recent"] for c in result["candidates"]}
    assert recent["C001"] < recent["C002"] < recent["C009"] < 0


def test_lunch_with_the_same_main_ingredient_lowers_the_menu(tools):
    # 닭고기 구이 at lunch: C001 (닭고기 볶음) is not filtered (other cooking type) but drops.
    lunch = {"status": "ok", "items": [{"main_category": "닭고기", "cooking_type": "구이"}]}
    result = every(tools, cond(tools, school_meal=lunch))
    assert score(result, "C001")["terms"]["lunch_main"] < 0
    assert score(result, "C002")["terms"]["lunch_main"] == 0
    assert "school_meal" in result["scoring"]["inputs"]


def test_same_protein_and_cooking_type_as_last_dinner_lower_the_menu(tools):
    # Last dinner C009 (쇠고기 구이): C003 is 쇠고기, C005 is 구이.
    result = every(tools, cond(tools), recent_menu_ids=["C009"])
    assert score(result, "C003")["terms"]["protein_repeat"] < 0
    assert score(result, "C005")["terms"]["cooking_repeat"] < 0
    assert score(result, "C002")["terms"]["protein_repeat"] == 0


def test_soup_and_braise_count_as_one_cooking_family(tools):
    # Last dinner C010 (찌개): C003 (국) and C004 (조림) repeat the salty-broth family.
    result = every(tools, cond(tools), recent_menu_ids=["C010"])
    assert score(result, "C003")["terms"]["cooking_repeat"] < 0
    assert score(result, "C004")["terms"]["cooking_repeat"] < 0
    assert score(result, "C001")["terms"]["cooking_repeat"] == 0


def test_vegetable_term_reads_the_ingredient_food_group(tools):
    result = every(tools, cond(tools))
    vegetable = {c["menu_id"]: c["score"]["terms"]["vegetable"] for c in result["candidates"]}
    # 양파·애호박·무·양배추 are 채소 rows; C004·C005·C010 have none, and C007 only
    # an optional 김치 garnish for adults.
    assert {m for m, v in vegetable.items() if v > 0} == {
        "C001",
        "C002",
        "C003",
        "C006",
        "C008",
        "C009",
    }


def test_served_challenge_vegetable_counts_as_a_vegetable(tools):
    # 두부조림 has no other vegetable; with 시금치 as the challenge it is served one.
    result = every(tools, cond(tools, challenge={"vegetable": "시금치"}))
    assert score(result, "C004")["terms"]["vegetable"] > 0


def test_missing_data_is_not_scored(tools):
    # No lunch, no records, unknown recent menu: nothing is guessed as 0 servings or a repeat.
    result = every(tools, cond(tools), recent_menu_ids=["X999"])
    for candidate in result["candidates"]:
        terms = candidate["score"]["terms"]
        assert terms["food_group_week"] == terms["lunch_main"] == 0
        assert terms["protein_repeat"] == terms["cooking_repeat"] == 0
    assert result["scoring"] == {"version": SCORE_VERSION, "inputs": ["recent_menu_ids"]}


def test_favorite_and_confirmation_terms(tools):
    result = every(tools, cond(tools), favorite_menu_ids=["C005"])
    assert score(result, "C005")["terms"]["favorite"] > 0
    unknown = every(tools, cond(tools, allergy_status="unknown"))
    assert all(c["score"]["terms"]["confirmation"] < 0 for c in unknown["candidates"])


def test_scoring_never_changes_the_filters(tools):
    plain = rank(tools, cond(tools, allergies=["돼지고기"]))
    scored = rank(
        tools,
        cond(tools, allergies=["돼지고기"]),
        favorite_menu_ids=["C002"],
        recent_menu_ids=["C001"],
        food_group_counts={"곡류": 9},
    )
    assert plain["rejected"] == scored["rejected"]
    assert "C002" not in ids(scored) and "C006" not in ids(scored)


def test_two_familiar_and_one_new(tools):
    result = rank(tools, cond(tools), favorite_menu_ids=["C004", "C005", "C009"])
    assert [c["is_new"] for c in result["candidates"]] == [False, False, True]


def test_same_input_same_result(tools):
    kwargs = {"recent_menu_ids": ["C001"], "food_group_counts": {"단백질": 2}}
    assert rank(tools, cond(tools), **kwargs) == rank(tools, cond(tools), **kwargs)


def test_refresh_skips_shown_menus_until_exhausted(tools):
    shown = []
    for _ in range(4):
        result = rank(tools, cond(tools), shown_menu_ids=shown)
        assert not set(ids(result)) & set(shown)
        shown += ids(result)
    assert sorted(shown) == sorted(f"C{n:03}" for n in range(1, 11))
    last = rank(tools, cond(tools), shown_menu_ids=shown)
    assert last["candidates"] == [] and last["exhausted"] is True


def test_filters_leaving_nothing_is_not_exhausted(tools):
    result = rank(tools, cond(tools, allergies=["대두", "돼지고기", "밀"]))
    assert result["candidates"] == [] and result["exhausted"] is False


def test_shown_menus_are_not_reported_as_rejected(tools):
    result = rank(tools, cond(tools), shown_menu_ids=["C001"])
    assert "C001" not in {r["menu_id"] for r in result["rejected"]}


def test_every_master_ingredient_needs_a_food_group(tmp_path, seed):
    import json

    from app.planning.catalog import DATA_DIR, CatalogError, load_catalog

    master = json.loads((DATA_DIR / "ingredients.json").read_text("utf-8"))
    del master[0]["food_group"]
    path = tmp_path / "ingredients.json"
    path.write_text(json.dumps(master, ensure_ascii=False), "utf-8")
    with pytest.raises(CatalogError, match="food_group"):
        load_catalog(DATA_DIR / "combos.json", path)


@pytest.mark.parametrize("score_version", [None, SCORE_VERSION])
def test_recent_menu_stays_out_when_other_safe_menus_are_available(tools, score_version):
    result = tools.rank_menus(
        cond(tools),
        recent_menu_ids=["C009"],
        favorite_menu_ids=["C003", "C009"],
        score_version=score_version,
    )

    assert ids(result)[0] == "C003"
    assert len(ids(result)) == 3
    assert "C009" not in ids(result)
    assert "C009" not in {row["menu_id"] for row in result["rejected"]}


@pytest.mark.parametrize("score_version", [None, SCORE_VERSION])
def test_recent_menus_fill_remaining_slots_after_other_safe_menus(tools, score_version):
    result = tools.rank_menus(
        cond(tools),
        recent_menu_ids=["C001", "C009"],
        shown_menu_ids=["C002", "C003", "C004", "C005", "C006", "C007", "C008"],
        score_version=score_version,
    )

    assert ids(result)[0] == "C010"
    assert set(ids(result)[1:]) == {"C001", "C009"}


def test_without_score_version_preserves_legacy_order_among_recent_fallbacks(tools):
    result = tools.rank_menus(
        cond(tools),
        recent_menu_ids=["C002", "C002", "C001"],
        shown_menu_ids=[f"C{number:03}" for number in range(3, 11)],
    )

    assert result["scoring"] is None
    assert all("score" not in c for c in result["candidates"])
    assert ids(result) == ["C001", "C002"]


def test_unknown_score_version_is_rejected(tools):
    with pytest.raises(ValueError, match="score_version"):
        tools.rank_menus(cond(tools), score_version="1999-01-01.v0")


def _answers(menu_id, vegetable, tasted, households):
    """One confirmed record per household; ``tasted`` of them tasted knowingly."""
    return [
        {
            "household_id": f"H{n}",
            "menu_id": menu_id,
            "vegetable": vegetable,
            "status": "confirmed",
            "tasted_knowingly": n < tasted,
        }
        for n in range(households)
    ]


def test_challenge_success_counts_every_household_but_hides_small_groups():
    from app.planning.meal_records import challenge_success_rates

    records = [
        *_answers("C001", "브로콜리", 4, 5),
        *_answers("C006", "당근", 1, 4),  # only 4 households: not shared
        {
            "household_id": "H0",
            "menu_id": "C001",
            "vegetable": "브로콜리",
            "status": "confirmed",
            "tasted_knowingly": None,
        },  # unknown: left out
        {
            "household_id": "H9",
            "menu_id": "C001",
            "vegetable": "브로콜리",
            "status": "not_eaten",
            "tasted_knowingly": None,
        },
    ]
    assert challenge_success_rates(records) == [
        {
            "menu_id": "C001",
            "vegetable": "브로콜리",
            "households": 5,
            "recorded": 5,
            "tasted": 4,
            "rate": 0.8,
        }
    ]


def test_challenge_success_ignores_rows_without_a_household():
    """#494 review: an empty, missing or null household must not reach the minimum of 5."""
    from app.planning.meal_records import challenge_success_rates

    four = _answers("C001", "브로콜리", 4, 4)
    row = four[0]
    missing = {key: value for key, value in row.items() if key != "household_id"}
    bad = [missing, *({**row, "household_id": value} for value in ("", "  ", None))]
    assert challenge_success_rates([*four, *bad]) == []
    five = _answers("C001", "브로콜리", 4, 5)
    assert challenge_success_rates([*five, *bad]) == challenge_success_rates(five)


def test_challenge_success_gives_each_household_one_share():
    """#494 review: a family that answers often must not decide the rate."""
    from app.planning.meal_records import challenge_success_rates

    records = _answers("C001", "브로콜리", 1, 5)  # only H0 tasted
    (result,) = challenge_success_rates([*records, *[records[0]] * 15])
    assert (result["tasted"], result["recorded"]) == (16, 20)
    assert result["rate"] == 0.2


@pytest.mark.parametrize("score_version", [None, SCORE_VERSION])
def test_challenge_success_is_shown_on_every_candidate(tools, score_version):
    from app.planning.meal_records import challenge_success_rates

    rates = challenge_success_rates(
        _answers("C001", "브로콜리", 4, 5) + _answers("C001", "당근", 1, 5)
    )
    plain = tools.rank_menus(cond(tools), score_version=score_version)
    shown = tools.rank_menus(cond(tools), score_version=score_version, challenge_success=rates)
    assert all("challenge_success" not in c for c in plain["candidates"])
    every_menu = {
        c["menu_id"]: c["challenge_success"]
        for c in every(tools, cond(tools), challenge_success=rates)["candidates"]
    }
    # No vegetable chosen: both vegetables add up. Menus without shared data stay None.
    assert every_menu["C001"] == {"tasted": 5, "recorded": 10, "rate": 0.5}
    assert every_menu["C002"] is None
    if score_version is None:  # the app's order (#309): the tasted menu comes first
        assert ids(shown)[0] == "C001"


def test_challenge_success_follows_the_chosen_vegetable(tools):
    from app.planning.meal_records import challenge_success_rates

    rates = challenge_success_rates(
        _answers("C001", "브로콜리", 4, 5) + _answers("C001", "당근", 1, 5)
    )
    result = every(tools, cond(tools, challenge={"vegetable": "당근"}), challenge_success=rates)
    assert score(result, "C001")["terms"]["challenge_success"] == 0.2
    assert next(c for c in result["candidates"] if c["menu_id"] == "C001")["challenge_success"] == {
        "tasted": 1,
        "recorded": 5,
        "rate": 0.2,
    }


def test_challenge_success_raises_the_score_and_never_rescues_filtered_menus(tools):
    from app.planning.meal_records import challenge_success_rates

    rates = challenge_success_rates(
        _answers("C003", "시금치", 5, 5) + _answers("C002", "당근", 5, 5)
    )
    base = every(tools, cond(tools))
    up = every(tools, cond(tools), challenge_success=rates)
    assert score(up, "C003")["total"] == score(base, "C003")["total"] + 1
    assert "challenge_success" in up["scoring"]["inputs"]
    blocked = rank(tools, cond(tools, allergies=["돼지고기"]), challenge_success=rates)
    assert "C002" not in ids(blocked)
    assert "C002" in {r["menu_id"] for r in blocked["rejected"]}
