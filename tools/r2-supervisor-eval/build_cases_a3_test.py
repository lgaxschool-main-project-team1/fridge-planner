# ruff: noqa: E501  (one scenario per line keeps the test set readable as a table)
"""Build the fixed A3 test set from real R3 Tool output (#328).

The development cases (``cases_a3.jsonl``) are hand-written. This test set is
not: every case runs the repository's R3 ``rank_menus`` the way graph A's
``propose_candidates`` does and builds the agent context with the graph's own
``planner_context``. Only the household situation (challenge vegetable, lunch,
week counts, favorite and recent menus, which product labels are unconfirmed,
allergy status) is set here.

The seed catalog has no ``verified`` menu yet, so, like the R3 tests, the ten
seed menus are promoted to ``verified`` in a temporary copy for this test only.
The set is deterministic: the same code builds the same file. Keep it fixed and
separate from the dev cases; compare models and prompt changes on it.

    python tools/r2-supervisor-eval/build_cases_a3_test.py            # writes cases_a3_test.jsonl
    python tools/r2-supervisor-eval/build_cases_a3_test.py --check    # fails if the file is stale
    python tools/r2-supervisor-eval/run_eval_a3.py --cases tools/r2-supervisor-eval/cases_a3_test.jsonl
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

from app.graphs import menu_planner as a3  # noqa: E402
from app.graphs.menu_choice import lunch_food_groups, with_today_lunch  # noqa: E402
from app.planning.catalog import DATA_DIR, load_catalog  # noqa: E402
from app.planning.menu_tools import R3MenuTools  # noqa: E402
from app.planning.school_meal import build_school_meal  # noqa: E402

OUT = Path(__file__).with_name("cases_a3_test.jsonl")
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
    "notes": "A3 test set fixture, not a real review",
}
# Lunch menus only from R3's reviewed school menu names (app.planning.school_meal),
# so every lunch maps and none is held as mapping_failed.
LUNCHES = {
    "none": [],
    "beef_soup": [{"menu": "흰쌀밥"}, {"menu": "쇠고기양팟국"}, {"menu": "청경채나물"}],
    "pork": [{"menu": "찹쌀밥"}, {"menu": "돼지두루치기"}, {"menu": "배추김치"}],
    "tofu_rice": [{"menu": "두부소보로덮밥"}, {"menu": "달걀당근볶음"}, {"menu": "콩나물"}],
}

# (case_id, challenge vegetable (None: skip today), lunch, week counts up to yesterday,
#  favorite menu IDs, recent dinner menu IDs, processed ingredients with no confirmed
#  product label, allergy status, note)
# fmt: off
SCENARIOS = [
    ("T01", "브로콜리", "none", {"곡류": 8, "단백질": 6, "채소": 5}, [], [], [], "known", "기본: 단골·확인 없음"),
    ("T02", "당근", "none", {"곡류": 8, "단백질": 6, "채소": 5}, ["C002"], [], [], "known", "단골이 R3 순서 가운데"),
    ("T03", "애호박", "none", {"곡류": 10, "단백질": 4, "채소": 6}, ["C010"], [], [], "known", "단골 순두부찌개, 단백질 덜 먹은 주"),
    ("T04", "시금치", "beef_soup", {"곡류": 9, "단백질": 7, "채소": 4}, [], [], [], "known", "점심 쇠고기, 후보 적음"),
    ("T05", "파프리카", "pork", {"곡류": 7, "단백질": 9, "채소": 5}, [], [], [], "known", "점심 돼지고기, 단백질 최다 주"),
    ("T06", "브로콜리", "none", {"곡류": 8, "단백질": 6, "채소": 5}, [], [], ["gochujang"], "known", "고추장 성분표 미확인"),
    ("T07", "브로콜리", "none", {"곡류": 8, "단백질": 6, "채소": 5}, ["C006"], [], ["curry_roux"], "known", "단골이지만 카레 성분표 미확인"),
    ("T08", "당근", "none", {"곡류": 8, "단백질": 6, "채소": 5}, [], [], [], "unknown", "알레르기 모름: 모두 확인 필요"),
    ("T09", None, "none", {"곡류": 7, "단백질": 7, "채소": 7}, [], [], [], "known", "도전 채소 쉬는 날"),
    ("T10", None, "beef_soup", {"곡류": 6, "단백질": 10, "채소": 6}, ["C007"], [], [], "known", "쉬는 날, 단백질 최다, 단골 국수"),
    ("T11", "애호박", "tofu_rice", {"곡류": 12, "단백질": 4, "채소": 5}, [], ["C005"], [], "known", "점심 두부덮밥, 곡류 최다"),
    ("T12", "파프리카", "none", {"곡류": 8, "단백질": 6, "채소": 5}, [], [], ["soy_sauce"], "known", "간장 성분표 미확인"),
    ("T13", "당근", "none", {"곡류": 8, "단백질": 6, "채소": 5}, ["C001", "C006"], ["C002"], [], "known", "단골 둘, 최근 돼지고기 볶음"),
    ("T14", "애호박", "none", {"곡류": 7, "단백질": 5, "채소": 7}, ["C010"], [], ["soft_tofu"], "known", "단골이지만 순두부 성분표 미확인"),
    ("T15", "브로콜리", "pork", {"곡류": 6, "단백질": 11, "채소": 4}, ["C001"], [], [], "known", "점심 돼지고기, 단백질 많이 먹은 주"),
    ("T16", None, "tofu_rice", {"곡류": 11, "단백질": 5, "채소": 5}, [], ["C004", "C010"], ["oil"], "known", "쉬는 날, 최근 두부 메뉴, 식용유 성분표 미확인"),
    ("T17", "브로콜리", "none", {"곡류": 8, "단백질": 6, "채소": 5}, ["C001"], ["C001", "C006"], [], "known", "최근 먹은 단골·메뉴가 후보에 남음: 최근 아닌 메뉴는 새 메뉴 하나(#359 R3 리뷰)"),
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
    folder = tempfile.mkdtemp(prefix="a3_test_catalog_")
    path = Path(folder) / "combos.json"
    path.write_text(json.dumps(combos, ensure_ascii=False), "utf-8")
    return load_catalog(path, DATA_DIR / "ingredients.json")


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


def conditions_for(catalog, vegetable, meal, unlabeled, allergy_status) -> dict[str, Any]:
    labels = {
        iid: {"status": "confirmed", "product_id": f"prod-{iid}", "allergens": item["allergens"]}
        for iid, item in catalog.ingredients.items()
        if item["processed"] and iid not in unlabeled
    }
    conditions: dict[str, Any] = {
        "allergies": [],
        "allergy_status": allergy_status,
        "required_exclusions": [],
        "preferences": {},
        "servings": {"adults": 2, "children": 1},
        "appliances": ["stove"],
        "school_meal": meal,
        "product_labels": labels,
        "current_product_ids": {iid: label["product_id"] for iid, label in labels.items()},
    }
    if vegetable:
        conditions["challenge"] = {"vegetable": vegetable}
    else:
        conditions["challenge"] = {"vegetable": "브로콜리"}
        conditions["preferences"] = {"skip_challenge_today": True}
    return conditions


def build_case(tools, catalog, scenario) -> dict[str, Any]:
    case_id, vegetable, lunch, week, favorites, recent, unlabeled, allergy, note = scenario
    unknown = set(unlabeled) - {i for i, item in catalog.ingredients.items() if item["processed"]}
    if unknown:
        raise ValueError(f"{case_id}: {sorted(unknown)} are not processed ingredients")
    meal = school_meal(lunch)
    conditions = conditions_for(catalog, vegetable, meal, set(unlabeled), allergy)
    guide = lunch_food_groups(meal)
    counts = with_today_lunch(week, guide)
    # Same call as graph A's propose_candidates (A2~A3), so the list is R3's order.
    ranked = tools.rank_menus(
        conditions,
        favorite_menu_ids=favorites,
        recent_menu_ids=recent,
        food_group_counts=counts,
        tried_menu_ids=[],
    )
    state = {"lunch_food_groups": guide, "food_group_counts": counts, "recent_menu_ids": recent}
    return {
        "case_id": case_id,
        "split": "test",
        "note": note,
        "source": "R3 rank_menus (seed menus promoted to verified for test)",
        "context": a3.planner_context(conditions, state),
        "candidates": ranked["candidates"],
    }


def build() -> str:
    catalog = verified_catalog()
    tools = R3MenuTools(catalog)
    header = (
        "// 고정 시험셋(test). 실제 R3 Tool(rank_menus) 출력과 그래프 A의 planner_context로 만든 사례. "
        "시드 메뉴 10개를 시험용으로만 verified로 올림(실제 검수 아님). "
        "build_cases_a3_test.py로 다시 만들 수 있음. 개발 사례(cases_a3.jsonl)와 섞지 않음."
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
            print("cases_a3_test.jsonl is out of date", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"{len(SCENARIOS)} cases -> {OUT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
