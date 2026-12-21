"""'처음 목록으로' rechecks saved candidates without ranking again (#247, #110)."""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmed_conditions

from app.planning.menu_tools import R3MenuTools


@pytest.fixture
def tools(tmp_path, seed):
    combos = [copy.deepcopy(c) for c in seed.combos]
    for combo in combos:
        combo["status"] = "verified"
        combo["verification"] = dict(VERIFIED_EVIDENCE)
        combo["time"]["measured"] = True
    return R3MenuTools(make_catalog(tmp_path, combos))


def cond(tools, **over):
    return confirmed_conditions(tools.catalog, **{"challenge": None, **over})


def saved_first_list(tools):
    return tools.rank_menus(cond(tools))["candidates"]


def ids(items):
    return [item["menu_id"] for item in items]


def test_same_conditions_keep_the_saved_list_in_order(tools):
    saved = saved_first_list(tools)
    result = tools.recheck_candidates(cond(tools), saved)
    assert ids(result["candidates"]) == ids(saved)
    assert result["dropped"] == []
    assert result["candidates"][0]["name"] == saved[0]["name"]


def test_a_new_allergy_drops_only_the_menus_it_affects(tools):
    saved = saved_first_list(tools)
    allergic = cond(tools, allergies=["대두"])
    rejected = {r["menu_id"] for r in tools.rank_menus(allergic)["rejected"]}
    result = tools.recheck_candidates(allergic, saved)
    dropped = {item["menu_id"]: item for item in result["dropped"]}
    # Same filter as ranking: a saved menu is dropped exactly when ranking rejects it.
    assert set(dropped) == rejected & set(ids(saved))
    assert dropped  # the allergy hits at least one saved menu
    assert all(item["reason"] == "not_eligible" and item["issues"] for item in dropped.values())
    assert ids(result["candidates"]) == [m for m in ids(saved) if m not in dropped]


def test_a_changed_version_is_dropped(tools):
    saved = saved_first_list(tools)
    stale = [{**saved[0], "version": saved[0]["version"] + 1}, *saved[1:]]
    result = tools.recheck_candidates(cond(tools), stale)
    assert result["dropped"] == [
        {
            "menu_id": saved[0]["menu_id"],
            "reason": "version_changed",
            "issues": [],
            "needs_confirmation": [],
        }
    ]
    assert ids(result["candidates"]) == ids(saved[1:])


def test_a_broken_saved_entry_is_not_a_version_change(tools):
    saved = saved_first_list(tools)
    broken = [{k: v for k, v in saved[0].items() if k != "version"}, *saved[1:]]
    result = tools.recheck_candidates(cond(tools), broken)
    assert [d["reason"] for d in result["dropped"]] == ["invalid_saved_candidate"]
    assert ids(result["candidates"]) == ids(saved[1:])


@pytest.mark.parametrize(
    "over",
    [
        {"challenge": {"vegetable": "브로콜리"}},  # challenge added after the save
        {"servings": {"adults": 2, "children": 0}},  # household changed
    ],
)
def test_kept_candidates_ask_for_todays_ingredients(tools, over):
    """A5·A6 must ask what A8 checks: rebuild the condition fields like rank_menus."""
    saved = saved_first_list(tools)
    today = cond(tools, **over)
    ranked = {item["menu_id"]: item for item in tools.rank_menus(today)["candidates"]}
    result = tools.recheck_candidates(today, saved)
    assert result["candidates"]
    fields = ("child_tip", "photo_targets", "manual_ingredients", "needs_confirmation")
    for item in result["candidates"]:
        saved_item = next(s for s in saved if s["menu_id"] == item["menu_id"])
        assert item["is_new"] == saved_item["is_new"]  # identity stays as saved
        if item["menu_id"] in ranked:
            assert {k: item[k] for k in fields} == {k: ranked[item["menu_id"]][k] for k in fields}


def test_challenge_vegetable_is_asked_after_recheck(tools):
    saved = saved_first_list(tools)
    c001 = next(item for item in saved if item["menu_id"] == "C001")
    assert "broccoli" not in {r["ingredient_id"] for r in c001["photo_targets"]}
    result = tools.recheck_candidates(cond(tools, challenge={"vegetable": "브로콜리"}), saved)
    kept = next(item for item in result["candidates"] if item["menu_id"] == "C001")
    asked = kept["photo_targets"] + kept["manual_ingredients"]
    assert "broccoli" in {r["ingredient_id"] for r in asked}


def test_unknown_allergy_status_drops_all_when_labels_must_be_resolved(tools):
    saved = saved_first_list(tools)
    unknown = cond(tools, allergy_status="unknown")
    result = tools.recheck_candidates(unknown, saved, require_resolved_labels=True)
    assert result["candidates"] == []
    assert len(result["dropped"]) == len(saved)


def test_recheck_never_ranks_again(tools, monkeypatch):
    saved = saved_first_list(tools)

    def fail(*args, **kwargs):
        raise AssertionError("the recheck must not call the candidate Tool")

    monkeypatch.setattr(tools, "rank_menus", fail)
    assert ids(tools.recheck_candidates(cond(tools), saved)["candidates"]) == ids(saved)


def test_a_menu_held_after_the_first_list_is_dropped(tools):
    saved = saved_first_list(tools)
    combo = next(c for c in tools.catalog.combos if c["combo_id"] == saved[0]["menu_id"])
    combo["menu_class"] = {"dinner": False}
    result = tools.recheck_candidates(cond(tools), saved)
    assert saved[0]["menu_id"] not in ids(result["candidates"])
    assert {
        "menu_id": saved[0]["menu_id"],
        "reason": "not_dinner",
        "issues": [],
        "needs_confirmation": [],
    } in result["dropped"]


def test_recheck_updates_stock_summary_for_new_challenge_and_preserves_order(tools):
    stock = [{"ingredient_id": "broccoli", "present": True}]
    other_ids = [combo["combo_id"] for combo in tools.catalog.combos if combo["combo_id"] != "C001"]
    saved = tools.rank_menus(cond(tools), stock=stock, shown_menu_ids=other_ids)["candidates"]
    today = cond(tools, challenge={"vegetable": "브로콜리"})
    old = next(c for c in saved if c["menu_id"] == "C001")
    restored = tools.recheck_candidates(today, saved, stock=stock)["candidates"]
    current = next(c for c in restored if c["menu_id"] == "C001")
    ranked = next(
        c
        for c in tools.rank_menus(today, stock=stock, shown_menu_ids=other_ids)["candidates"]
        if c["menu_id"] == "C001"
    )
    assert (old["stock_summary"]["have"], old["stock_summary"]["total"]) == (0, 3)
    assert (current["stock_summary"]["have"], current["stock_summary"]["total"]) == (1, 4)
    assert current["stock_summary"] == ranked["stock_summary"]
    assert current["stock"] == ranked["stock"]
    assert ids(restored) == [item for item in ids(saved) if item in ids(restored)]
    assert "stock_tier" not in current
    for no_stock in (None, [], [{"ingredient_id": "broccoli", "present": None}]):
        cleared = tools.recheck_candidates(today, restored, stock=no_stock)["candidates"]
        assert all(
            not ({"stock", "stock_ready", "stock_tier", "stock_summary"} & c.keys())
            for c in cleared
        )
