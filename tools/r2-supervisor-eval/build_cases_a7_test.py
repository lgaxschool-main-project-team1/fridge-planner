# ruff: noqa: E501  (one scenario per line keeps the test set readable as a table)
"""Build the fixed A7 test set from real R3 Tool output (#328).

The development cases (``cases_a7.jsonl``) are hand-written. This test set is
not: every case runs the repository's R3 tools the way graph A does
(``rank_menus`` for A2~A3, then ``suggest_alternatives`` for A7) and builds the
agent context with the graph's own ``coordination_context``. Only the household
situation (conditions, lunch, week counts, which ingredient is missing) is set
here.

The seed catalog has no ``verified`` menu yet, so, like the R3 tests, the ten
seed menus are promoted to ``verified`` in a temporary copy for this test only.
The set is deterministic: the same code builds the same file. Keep it fixed and
separate from the dev cases; compare models and prompt changes on it.

    python tools/r2-supervisor-eval/build_cases_a7_test.py            # writes cases_a7_test.jsonl
    python tools/r2-supervisor-eval/build_cases_a7_test.py --check    # fails if the file is stale
"""

import argparse
import copy
import json
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.graphs import alternative_coordinator as a7  # noqa: E402
from app.graphs.graph_a import _required_from  # noqa: E402
from app.graphs.menu_choice import lunch_food_groups, with_today_lunch  # noqa: E402
from app.planning.catalog import DATA_DIR, load_catalog  # noqa: E402
from app.planning.menu_tools import R3MenuTools  # noqa: E402
from app.planning.school_meal import build_school_meal  # noqa: E402

OUT = Path(__file__).with_name("cases_a7_test.jsonl")
MEAL_DATE = date(2026, 11, 2)
SOURCE = "test-school"
# Test-only review evidence, as in backend/tests/conftest.py (not a real review).
EVIDENCE = {
    "cooked": True,
    "cooked_by": ["R3", "R5"],
    "cooked_on": "2026-11-20",
    "photo_keys": ["review/test.jpg"],
    "checklist": {
        "split_point_works": True,
        "amounts_ok": True,
        "time_ok": True,
        "challenge_awareness_ok": True,
    },
    "notes": "A7 test set fixture, not a real review",
}
# Lunch menus only from R3's reviewed school menu names (app.planning.school_meal),
# so every lunch maps and none is held as mapping_failed.
LUNCHES = {
    "none": [],
    "beef_soup": [{"menu": "흰쌀밥"}, {"menu": "쇠고기양팟국"}, {"menu": "청경채나물"}],
    "pork": [{"menu": "찹쌀밥"}, {"menu": "돼지두루치기"}, {"menu": "배추김치"}],
    "tofu_rice": [{"menu": "두부소보로덮밥"}, {"menu": "달걀당근볶음"}, {"menu": "콩나물"}],
}

# (case_id, selected menu, missing ingredient IDs, challenge vegetable,
#  lunch, week counts up to yesterday, recent dinner menu IDs, note)
# fmt: off
SCENARIOS = [
    ("T01", "C001", ["chicken_thigh"], "브로콜리", "none", {"곡류": 8, "단백질": 6, "채소": 5}, [], "주재료 하나 없음"),
    ("T02", "C001", ["chicken_thigh", "zucchini", "onion"], "브로콜리", "none", {"곡류": 8, "단백질": 6, "채소": 5}, [], "재료 셋 없음"),
    ("T03", "C002", ["pork_shoulder"], "당근", "beef_soup", {"곡류": 9, "단백질": 7, "채소": 4}, ["C004"], "점심 단백질, 주재료 없음"),
    ("T04", "C003", ["beef_brisket"], "시금치", "pork", {"곡류": 7, "단백질": 9, "채소": 5}, [], "주간 단백질 최다"),
    ("T05", "C004", ["tofu"], "애호박", "none", {"곡류": 10, "단백질": 4, "채소": 6}, ["C005"], "두부만 없음"),
    ("T06", "C005", ["mackerel"], "애호박", "tofu_rice", {"곡류": 9, "단백질": 5, "채소": 5}, ["C001", "C004"], "생선 없음, 점심 두부덮밥"),
    ("T07", "C006", ["pork_shoulder", "potato"], "브로콜리", "none", {"곡류": 6, "단백질": 6, "채소": 8}, [], "재료 둘 없음"),
    ("T08", "C007", ["noodle_wheat"], "당근", "tofu_rice", {"곡류": 11, "단백질": 4, "채소": 5}, [], "점심 곡류·단백질, 곡류 최다"),
    ("T09", "C008", ["squid"], "파프리카", "pork", {"곡류": 7, "단백질": 8, "채소": 4}, ["C002"], "해산물 없음"),
    ("T10", "C009", ["beef_sirloin", "onion"], "브로콜리", "beef_soup", {"곡류": 8, "단백질": 8, "채소": 3}, [], "점심 쇠고기"),
    ("T11", "C010", ["soft_tofu"], "애호박", "none", {"곡류": 7, "단백질": 5, "채소": 7}, ["C004", "C006"], "순두부만 없음"),
    ("T12", "C001", ["onion"], None, "none", {"곡류": 7, "단백질": 7, "채소": 7}, [], "도전 채소 쉬는 날"),
    ("T13", "C006", ["potato"], "브로콜리", "pork", {"곡류": 9, "단백질": 6, "채소": 4}, ["C001", "C002", "C003"], "최근 메뉴 많음"),
    ("T14", "C010", ["soft_tofu"], "애호박", "tofu_rice", {"곡류": 12, "단백질": 4, "채소": 5}, ["C005"], "점심 두부, 곡류 최다"),
    ("T15", "C003", ["radish"], "시금치", "tofu_rice", {"곡류": 12, "단백질": 5, "채소": 3}, ["C010"], "곡류 많이 먹은 주"),
    ("T16", "C009", ["beef_sirloin"], "파프리카", "none", {"곡류": 6, "단백질": 10, "채소": 6}, [], "단백질 최다 주"),
]
# fmt: on


def verified_catalog():
    seed = load_catalog()
    combos = []
    for combo in seed.combos:
        combo = copy.deepcopy(combo)
        combo["status"] = "verified"
        combo["verification"] = dict(EVIDENCE)
        combo["time"]["measured"] = True
        combos.append(combo)
    folder = tempfile.mkdtemp(prefix="a7_test_catalog_")
    path = Path(folder) / "combos.json"
    path.write_text(json.dumps(combos, ensure_ascii=False), "utf-8")
    return load_catalog(path, DATA_DIR / "ingredients.json")


def base_conditions(catalog, vegetable: str | None, school_meal: dict) -> dict[str, Any]:
    labels = {
        iid: {"status": "confirmed", "product_id": f"prod-{iid}", "allergens": item["allergens"]}
        for iid, item in catalog.ingredients.items()
        if item["processed"]
    }
    conditions: dict[str, Any] = {
        "allergies": [],
        "allergy_status": "known",
        "required_exclusions": [],
        "preferences": {},
        "servings": {"adults": 2, "children": 1},
        "appliances": ["stove"],
        "school_meal": school_meal,
        "product_labels": labels,
        "current_product_ids": {iid: label["product_id"] for iid, label in labels.items()},
    }
    if vegetable:
        conditions["challenge"] = {"vegetable": vegetable}
    else:
        conditions["challenge"] = {"vegetable": "브로콜리"}
        conditions["preferences"] = {"skip_challenge_today": True}
    return conditions


def school_meal(kind: str) -> dict[str, Any]:
    items = LUNCHES[kind]
    if not items:
        return {"status": "none", "items": []}
    row = {
        "source_id": SOURCE,
        "date": MEAL_DATE.isoformat(),
        "meal": "lunch",
        "confirmed": True,
        "items": items,
    }
    return build_school_meal([row], source_id=SOURCE, meal_date=MEAL_DATE)


def build_case(tools, catalog, scenario) -> dict[str, Any]:
    case_id, menu_id, missing, vegetable, lunch, week, recent, note = scenario
    meal = school_meal(lunch)
    conditions = base_conditions(catalog, vegetable, meal)
    guide = lunch_food_groups(meal)
    counts = with_today_lunch(week, guide)
    ranked = tools.rank_menus(
        conditions,
        recent_menu_ids=recent,
        food_group_counts=counts,
        shown_menu_ids=(),
    )
    # The parent's pick: the named menu, as the A4 choice (it must have passed A2~A3).
    # Not on the first screen: the parent refreshed, with the same recent menus and
    # week counts as the first call (#361 R3 review), and the note says so.
    pool = {c["menu_id"]: c for c in ranked["candidates"]}
    selected = pool.get(menu_id)
    if selected is None:
        selected = _after_refresh(tools, conditions, menu_id, recent, counts, ranked)
        note = f"{note} (새로고침 후 선택)"
    required, _ = _required_from(selected)
    ids = {item["ingredient_id"] for item in required}
    unknown = set(missing) - ids
    if unknown:
        raise ValueError(f"{case_id}: {sorted(unknown)} not in {menu_id}")
    presence = {item["ingredient_id"]: item["ingredient_id"] not in missing for item in required}
    rows = [{"ingredient_id": iid, "present": value} for iid, value in presence.items()]
    alternatives = tools.suggest_alternatives(
        selected["menu_id"],
        selected["version"],
        conditions,
        rows,
        recent_menu_ids=recent,
        tried_menu_ids=[],
    )
    state = {
        "selected_menu": selected,
        "required_ingredients": required,
        "presence": presence,
        "without_ingredient_ids": [],
        "lunch_food_groups": guide,
        "food_group_counts": counts,
        "conditions": conditions,
    }
    names = {item["ingredient_id"]: item["name"] for item in required}
    return {
        "case_id": f"{case_id}_{selected['menu_id']}",
        "split": "test",
        "note": note,
        "source": "R3 rank_menus + suggest_alternatives (seed menus promoted to verified for test)",
        "names": names,
        "context": a7.coordination_context(state),
        "alternatives": {
            "candidates": alternatives["candidates"],
            "shopping_ingredients": alternatives["shopping_ingredients"],
        },
    }


def _after_refresh(tools, conditions, menu_id, recent, counts, first):
    # rank_menus returns at most three; each refresh marks the menus already shown.
    shown = [c["menu_id"] for c in first["candidates"]]
    for _ in range(10):
        result = tools.rank_menus(
            conditions,
            recent_menu_ids=recent,
            food_group_counts=counts,
            shown_menu_ids=shown,
        )
        for candidate in result["candidates"]:
            if candidate["menu_id"] == menu_id:
                return candidate
        if not result["candidates"]:
            break
        shown += [c["menu_id"] for c in result["candidates"]]
    raise ValueError(f"{menu_id} does not pass A2~A3 under these conditions")


def build() -> str:
    catalog = verified_catalog()
    tools = R3MenuTools(catalog)
    header = (
        "// 고정 시험셋(test). 실제 R3 Tool(rank_menus→suggest_alternatives) 출력과 그래프 A의 "
        "coordination_context로 만든 사례. 시드 메뉴 10개를 시험용으로만 verified로 올림(실제 검수 아님). "
        "build_cases_a7_test.py로 다시 만들 수 있음. 개발 사례(cases_a7.jsonl)와 섞지 않음."
    )
    lines = [header]
    for scenario in SCENARIOS:
        lines.append(json.dumps(build_case(tools, catalog, scenario), ensure_ascii=False))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if the file is out of date")
    args = parser.parse_args(argv)
    text = build()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print("cases_a7_test.jsonl is out of date", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"{len(SCENARIOS)} cases -> {OUT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
