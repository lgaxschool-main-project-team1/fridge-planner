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
        {"menu_id": saved[0]["menu_id"], "reason": "version_changed", "issues": []}
    ]
    assert ids(result["candidates"]) == ids(saved[1:])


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
