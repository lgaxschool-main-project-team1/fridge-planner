"""Child split status (#309): together | split | pending, and AI split review records."""

import copy
import json

import pytest
from conftest import base_conditions, make_catalog
from planning_helpers import confirmations, confirmed_conditions
from test_menu_list import reviewed

from app.planning import catalog as catalog_module
from app.planning import child_split
from app.planning.catalog import CatalogError, check, content_hash, is_data_reviewed
from app.planning.child_split import apply_child_splits, child_split_status
from app.planning.menu_tools import R3MenuTools

TIP = "다 익으면 아이 몫을 먼저 덜어 아이 그릇에 담아요"


def _together(combo):
    """C001 without its split point: the gochujang row stays an adult finish."""
    combo = copy.deepcopy(combo)
    combo["split"] = None
    combo["finishes"] = {"adult": [], "child": []}
    combo["child_tip"] = TIP
    combo["verification"].get("checklist", {}).pop("split_point_works", None)
    return combo


def _pending(combo):
    """Gochujang in the common steps and no split: the child's portion gets it."""
    combo = _together(combo)
    for row in combo["ingredients"]:
        if row["ingredient_id"] == "gochujang":
            row["role"] = "common"
    return combo


def _record(combo, outcome="split", **over):
    record = {
        "combo_id": combo["combo_id"],
        "base_version": combo["version"],
        "base_content_sha256": content_hash(combo),
        "method": "ai_dual_review",
        "criteria_version": "2026-12-08",
        "models": [
            {"model": "first", "date": "2026-12-08", "verdict": outcome},
            {"model": "second", "date": "2026-12-08", "verdict": outcome},
        ],
        "outcome": outcome,
        "reason": "고추장은 아이 몫에 넣지 않는다",
        "evidence": "원문 3단계에서 고추장을 넣는다",
    }
    if outcome == "split":
        record.update(
            target_version=combo["version"] + 1,
            after_step=3,
            instruction="고추장을 넣기 전에 아이 몫을 먼저 덜어 낸다",
            common_steps=copy.deepcopy(combo["common_steps"]),
            finishes={
                "adult": [{"no": 1, "text": "남은 팬에 고추장을 넣고 볶는다", "minutes": 2}],
                "child": [{"no": 1, "text": "덜어 둔 볶음을 아이 접시에 담는다", "minutes": 1}],
            },
            adult_finish_ingredient_ids=["gochujang"],
        )
    return {**record, **over}


def test_status_follows_the_child_portion(seed):
    c001 = seed.combos[0]
    assert child_split_status(c001) == "split"
    assert child_split_status(_together(c001)) == "together"
    assert child_split_status(_pending(c001)) == "pending"


@pytest.mark.parametrize(("word", "status"), [("청양고추", "pending"), ("오이고추", "together")])
def test_strong_names_in_the_child_steps_count(seed, word, status):
    combo = _together(seed.combos[0])
    combo["common_steps"][-1]["text"] += f" {word}를 넣는다"
    assert child_split_status(combo) == status


def test_pending_menu_is_held_only_for_households_with_children(tmp_path, verified_catalog):
    catalog = make_catalog(tmp_path, [_pending(verified_catalog.combos[0])])
    tools = R3MenuTools(catalog)

    ranked = tools.rank_menus(confirmed_conditions(catalog))
    assert ranked["candidates"] == []
    assert [i["code"] for i in ranked["rejected"][0]["issues"]] == ["child_split_pending"]
    no_child = base_conditions(servings={"adults": 2, "children": 0})
    assert [c["menu_id"] for c in tools.rank_menus(no_child)["candidates"]] == ["C001"]


def test_recheck_holds_a_pending_menu_when_a_child_is_added(tmp_path, verified_catalog):
    # R2 review: picked for adults only, then a child joins before approval (A8·A9).
    catalog = make_catalog(tmp_path, [_pending(verified_catalog.combos[0])])
    tools = R3MenuTools(catalog)
    adults = confirmed_conditions(catalog, servings={"adults": 2, "children": 0})
    assert confirmations(tools, adults)  # the menu was a candidate for adults only
    present = [
        {"ingredient_id": row["ingredient_id"], "present": True}
        for row in catalog.combos[0]["ingredients"]
    ]
    assert tools.recheck_plan("C001", 1, adults, present)["ok"]
    with_child = confirmed_conditions(catalog)
    final = tools.recheck_plan("C001", 1, with_child, present)
    assert not final["ok"] and final["child_tip"] is None
    assert "child_split_pending" in [i["code"] for i in final["issues"]]


def test_together_menu_keeps_its_tip(tmp_path, verified_catalog):
    catalog = make_catalog(tmp_path, [_together(verified_catalog.combos[0])])
    candidate = R3MenuTools(catalog).rank_menus(confirmed_conditions(catalog))["candidates"][0]
    assert candidate["child_tip"] == TIP


def test_list_shows_and_filters_the_status(tmp_path, seed):
    combos = reviewed([seed.combos[0], {**_pending(seed.combos[1]), "combo_id": "C002"}])
    tools = R3MenuTools(make_catalog(tmp_path, combos))
    conditions = base_conditions(challenge=None)

    listed = {i["menu_id"]: i["child_split"] for i in tools.menu_list(conditions)["items"]}
    assert listed["C001"] == "split"
    pending = tools.menu_list(conditions, child_split="pending")
    assert [i["menu_id"] for i in pending["items"]] == ["C002"]
    assert tools.menu_list(conditions, child_split="together")["status"] == "not_found"
    with pytest.raises(ValueError):
        tools.menu_list(conditions, child_split="mild")


def test_agreeing_split_review_adds_a_split_version(tmp_path, seed):
    combo = _pending(seed.combos[0])
    combos = [combo]
    apply_child_splits(combos, [_record(combo)], {("C001", 1): content_hash(combo)})

    catalog = make_catalog(tmp_path, combos)
    check(catalog)
    latest = catalog.get("C001", 2)
    assert child_split_status(latest) == "split"
    assert latest["split"]["after_step"] == latest["common_steps"][-1]["no"]
    assert "child_tip" not in latest
    roles = {row["ingredient_id"]: row["role"] for row in latest["ingredients"]}
    assert roles["gochujang"] == "adult_finish"
    assert latest["child_split_review"]["label"] == child_split.REVIEW_LABEL
    assert child_split_status(catalog.get("C001", 1)) == "pending"


def test_split_moves_every_row_of_a_spicy_ingredient(seed):
    # 제육불고기 lists 고추장 twice: for the marinade and for the dip.
    combo = _pending(seed.combos[0])
    row = next(r for r in combo["ingredients"] if r["ingredient_id"] == "gochujang")
    combo["ingredients"].append(copy.deepcopy(row))
    combos = [combo]
    apply_child_splits(combos, [_record(combo)], {("C001", 1): content_hash(combo)})
    roles = [r["role"] for r in combos[1]["ingredients"] if r["ingredient_id"] == "gochujang"]
    assert roles == ["adult_finish", "adult_finish"]


def test_agreeing_together_review_clears_pending(seed):
    combo = _pending(seed.combos[0])
    apply_child_splits([combo], [_record(combo, "together")], {("C001", 1): content_hash(combo)})
    assert child_split_status(combo) == "together"


def test_changed_content_ignores_the_review(seed):
    combo = _pending(seed.combos[0])
    combos = [combo]
    apply_child_splits(combos, [_record(combo)], {("C001", 1): "sha256:other"})
    assert len(combos) == 1 and child_split_status(combo) == "pending"


@pytest.mark.parametrize(
    ("text", "loads"),
    [
        ("청양고추를 넣고 1분 더 볶는다", False),
        ("아이 접시는 겨자 양념을 붓지 않고 낸다", True),  # F0825
        ("와사비 초간장 없이 낸다", True),
        ("고춧가루를 넣기 전에 덜어 둔다", True),
    ],
)
def test_child_steps_must_not_add_strong_spice(seed, text, loads):
    combo = _pending(seed.combos[0])
    record = _record(combo)
    record["common_steps"][-1]["text"] = text
    combos = [combo]

    def apply():
        apply_child_splits(combos, [record], {("C001", 1): content_hash(combo)})

    if loads:
        apply()
        assert child_split_status(combos[-1]) == "split"
    else:
        with pytest.raises(CatalogError, match="child steps still add"):
            apply()


@pytest.mark.parametrize(
    "broken",
    [
        {"reviewed_by": "R3"},
        {"cross_checked_by": "R5"},
        {"method": "human"},
        {"models": [{"model": "first", "date": "2026-12-08", "verdict": "split"}]},
        {
            "models": [
                {"model": "first", "date": "2026-12-08", "verdict": "split"},
                {"model": "second", "date": "2026-12-08", "verdict": "together"},
            ]
        },
        {"after_step": 2},
        {"target_version": 1},
        {"finishes": {"adult": [], "child": []}},
        {"adult_finish_ingredient_ids": ["broccoli"]},
        {"adult_finish_ingredient_ids": []},  # gochujang would stay in the child's portion
        {  # one model's verdict copied twice is not a cross review
            "models": [
                {"model": "first", "date": "2026-12-08", "verdict": "split"},
                {"model": "first", "date": "2026-12-08", "verdict": "split"},
            ]
        },
    ],
)
def test_incomplete_or_person_records_stop_loading(seed, broken):
    combo = _pending(seed.combos[0])
    with pytest.raises(CatalogError, match="child_split"):
        apply_child_splits([combo], [_record(combo, **broken)], {("C001", 1): content_hash(combo)})


def test_real_menu_review_matches_the_loader_hash(tmp_path, monkeypatch):
    """Records hash the menu as converted, before ai_review attaches servings."""
    raw = json.loads(catalog_module.IMPORTED[0].read_text("utf-8"))
    ai = json.loads(catalog_module.AI_REVIEWS.read_text("utf-8"))
    reviewed_ids = {r["combo_id"] for r in ai}
    loaded = catalog_module.load_catalog(include_imported=True)
    combo = next(
        c
        for c in raw
        if c["combo_id"] in reviewed_ids
        and len(c["common_steps"]) >= 2
        # the kept steps must not tell the cook to add a strong spice themselves
        and not child_split.spicy_added_in_text(
            {**c, "common_steps": c["common_steps"][:-1], "finishes": {"child": []}}
        )
        and child_split_status(loaded.get(c["combo_id"], c["version"])) == "pending"
    )
    steps = combo["common_steps"]
    record = _record(
        combo,
        after_step=steps[-2]["no"],
        common_steps=steps[:-1],
        adult_finish_ingredient_ids=[
            row["ingredient_id"]
            for row in combo["ingredients"]
            if row["role"] == "common" and row["ingredient_id"] in child_split._net()[0]
        ],
    )
    path = tmp_path / "child_split.json"
    path.write_text(json.dumps([record], ensure_ascii=False), "utf-8")
    monkeypatch.setattr(child_split, "CHILD_SPLIT_REVIEWS", path)

    catalog = catalog_module.load_catalog(include_imported=True)
    latest = catalog.get(combo["combo_id"], catalog.latest_version(combo["combo_id"]))
    assert latest["version"] == combo["version"] + 1
    assert child_split_status(latest) == "split"
    assert is_data_reviewed(latest)  # ai_review attached before the version moved


def test_shipped_records_match_the_menus_they_reviewed():
    """A stale record would be ignored silently and leave the menu pending: fail here."""
    records = json.loads(child_split.CHILD_SPLIT_REVIEWS.read_text("utf-8"))
    raw = json.loads(catalog_module.IMPORTED[0].read_text("utf-8"))
    raw += json.loads(catalog_module.IMPORTED_HOME[0].read_text("utf-8"))
    hashes = {(c["combo_id"], c["version"]): content_hash(c) for c in raw}
    for record in records:
        key = (record["combo_id"], record["base_version"])
        assert hashes.get(key) == record["base_content_sha256"], key
    catalog_module.load_catalog(include_imported=True)  # complete records only
