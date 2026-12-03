"""Convert the 식품안전나라 dinner drafts to catalog menus (status ``candidate``).

Stored in ``data/foodsafety_combos.json`` and ``data/foodsafety_ingredients.json`` and
loaded only with ``load_catalog(include_imported=True)``: they have no team data
review yet (#239), so recommendations, lists and the demo do not read them.

Safety (CLAUDE.md allergy rules): an ingredient missing from the reviewed master gets
a generated ID, allergen codes guessed from its name (over-inclusive, so a family
allergy can only remove more menus), ``processed: true`` so the parent must confirm
the product label before approval, and ``food_group: 미확인`` so no score counts it.
Nothing the source does not say is invented: no challenge options (child awareness
not reviewed), no health tip text, and amounts the source lacks stay ``적당량``.

Run from backend/:
    python -m app.planning.importers.foodsafety_catalog
"""

import hashlib
import json
from typing import Any

from app.planning import allergens
from app.planning.catalog import DATA_DIR, Catalog, load_catalog
from app.planning.importers.foodsafety import suggest_allergens

DRAFTS = DATA_DIR / "imports" / "foodsafety_drafts.json"
COMBOS_OUT = DATA_DIR / "foodsafety_combos.json"
INGREDIENTS_OUT = DATA_DIR / "foodsafety_ingredients.json"

# shortcut: the source gives no servings, so every recipe is one batch for 2 adults
# and 1 child; replace per recipe when the team reviews its amounts.
SERVINGS_BASIS = {"adults": 2, "children": 1}
CHILD_TIP = "다 익으면 아이 몫을 먼저 덜어 아이 그릇에 담아요"
UNITS = {"g": "g", "ml": "ml", "개": "개", "Ts": "큰술", "ts": "작은술", "줌": "줌"}
# First ingredient whose name matches decides the school-meal overlap category.
MAIN_CATEGORY = (
    ("닭고기", ("닭",)),
    ("돼지고기", ("돼지", "삼겹", "목살", "베이컨", "햄", "소시지")),
    ("쇠고기", ("소고기", "쇠고기", "양지", "사태", "차돌", "우둔", "등심", "안심")),
    (
        "생선",
        ("고등어", "연어", "대구", "갈치", "삼치", "동태", "명태", "조기", "가자미", "참치")
        + ("생선",),
    ),
    (
        "해산물",
        (
            "새우",
            "오징어",
            "조개",
            "바지락",
            "굴",
            "홍합",
            "꽃게",
            "게살",
            "대게",
            "전복",
            "낙지",
            "문어",
            "주꾸미",
        ),
    ),
    ("두부", ("두부",)),
    ("달걀", ("달걀", "계란")),
    ("면", ("국수", "소면", "우동", "파스타", "스파게티", "면")),
)
# Seasoning raw materials (CLAUDE.md: 간장→대두·밀). Many 된장·굴소스 products add
# wheat, so an unreviewed name gets both; the parent's label check can only narrow it.
FERMENTED_SEASONINGS = ("간장", "된장", "고추장", "쌈장", "춘장", "굴소스", "미소")
SEASONING_ALLERGENS = frozenset({"대두", "밀"})
NOTES = (
    "식품안전나라 조리식품의 레시피 DB(COOKRCP01) RCP_SEQ {seq} 변환. "
    "분량은 원문 1회분, 인원·시간은 추정, 재료 사전에 없는 재료는 이름 기반 알레르기 "
    "추정(넓게)이며 승인 전 부모 성분 확인 필요."
)


def generated_id(name: str) -> str:
    return "fs_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]


def amount(raw: dict[str, Any] | None) -> dict[str, Any]:
    unit = UNITS.get((raw or {}).get("unit"))
    value = (raw or {}).get("value")
    if unit is None or not isinstance(value, (int, float)) or value <= 0:
        return {"unit": "적당량"}  # quantities.QUALITATIVE_UNITS: no shortage math
    return {"unit": unit, "fixed": {"min": value, "max": value}}


def guessed_codes(name: str) -> list[str]:
    codes = set(suggest_allergens(name)) | allergens.codes_named_in(name)
    names = {allergens.ALLERGENS[code] for code in codes}
    if any(word in name for word in FERMENTED_SEASONINGS):
        names |= SEASONING_ALLERGENS
    return sorted(names)


def main_category(names: list[str]) -> str:
    for name in names:
        for category, words in MAIN_CATEGORY:
            if any(word in name for word in words):
                return category
    return "기타"


def to_combo(
    draft: dict[str, Any], combo_id: str, catalog: Catalog, generated: dict[str, dict]
) -> dict[str, Any] | None:
    rows = []
    for ing in draft["ingredients"]:
        name = ing["name"].strip()
        if not name or name == draft["name"]:
            continue
        iid = ing["ingredient_id"]
        master = catalog.ingredients.get(iid) if iid else None
        if master is None:
            iid = generated_id(name)
            generated.setdefault(
                iid,
                {
                    "ingredient_id": iid,
                    "name": name,
                    "allergens": guessed_codes(name),
                    "processed": True,
                    "food_group": "미확인",
                    "allergens_reviewed": False,
                    "note": "식품안전나라 레시피에서 추가, 이름 기반 알레르기 추정",
                },
            )
            codes, processed = generated[iid]["allergens"], True
        else:
            codes, processed = [], bool(master["processed"])
        rows.append(
            {
                "ingredient_id": iid,
                "name": name,
                "role": "common",
                "allergens": codes,
                "processed": processed,
                "amount": amount(ing["amount"]),
            }
        )
    steps = [
        {"no": i, "text": s["text"], "minutes": 0}
        for i, s in enumerate((s for s in draft["steps"] if s["text"].strip()), 1)
    ]
    if not rows or not steps:
        return None
    return {
        "combo_id": combo_id,
        "version": 1,
        "name": draft["name"][:60],
        "status": "candidate",
        "main_category": main_category([r["name"] for r in rows]),
        "cooking_type": draft["suggested_cooking_type"],
        "servings_basis": dict(SERVINGS_BASIS),
        "time": {"total_min": 30, "active_min": 20, "measured": False},
        "ingredients": rows,
        "common_steps": steps,
        "split": None,
        "finishes": {"adult": [], "child": []},
        "child_tip": CHILD_TIP,
        "challenge_slot": {"recognizable": True, "options": []},
        "appliances": {
            "required": [],
            "required_any_of": [["가스레인지_인덕션", "오븐", "에어프라이어", "전자레인지"]],
        },
        "allergens": {
            "contains": sorted({c for r in rows for c in r["allergens"]}),
            "optional_adds": {},
            "may_contain_via_processed": sorted(
                {r["ingredient_id"] for r in rows if r["processed"]}
            ),
        },
        "verification": {"cooked": False, "notes": NOTES.format(seq=draft["source"]["rcp_seq"])},
    }


def build(drafts: list[dict], catalog: Catalog) -> tuple[list[dict], list[dict], list[str]]:
    combos, generated, skipped = [], {}, []
    for draft in drafts:
        combo_id = f"F{int(draft['source']['rcp_seq']):04d}"
        combo = to_combo(draft, combo_id, catalog, generated)
        if combo is None:
            skipped.append(draft["draft_id"])
        else:
            combos.append(combo)
    return combos, sorted(generated.values(), key=lambda i: i["ingredient_id"]), skipped


def main() -> int:
    drafts = json.loads(DRAFTS.read_text("utf-8"))
    combos, ingredients, skipped = build(drafts, load_catalog())
    for path, data in ((COMBOS_OUT, combos), (INGREDIENTS_OUT, ingredients)):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"menus {len(combos)}, generated ingredients {len(ingredients)}, skipped {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
