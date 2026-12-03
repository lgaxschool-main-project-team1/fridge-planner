"""식품안전나라 '조리식품의 레시피 DB'(COOKRCP01) → R3 등록 초안.

Public source only (team decision 2026-11-21: 공공 API 레시피만 사용).
A draft is NOT a reviewed combination. It keeps the source text and attribution,
parses ingredients and steps, and *suggests* allergens and flags for a person to
check. Steps that mince or mix are flagged, not rejected: if the challenge
vegetable is used that way, the option needs a way to tell the child (awareness),
because a bite counts when the child knew it was that vegetable.
The fields that make a 원잇 combination (공통 준비 → 분리 지점 → 각자 마무리,
아이 분량, 도전 채소 옵션, 가전 조건) are left as TODO for R3, and the result
still has to be cooked and reviewed (R3·R5) before it can become ``verified``.

API: https://openapi.foodsafetykorea.go.kr/api/{key}/COOKRCP01/json/{start}/{end}
The key comes from the FOODSAFETY_API_KEY environment variable and is never
printed or stored. The provider's terms of use must be checked before release.

CLI:
    FOODSAFETY_API_KEY=... python -m app.planning.importers.foodsafety --start 1 --end 200 \
        --out app/planning/data/imports/foodsafety_drafts.json
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from app.planning.catalog import Catalog, load_catalog

SERVICE = "COOKRCP01"
BASE_URL = "https://openapi.foodsafetykorea.go.kr/api"
PAGE_SIZE = 100
DINNER_CATEGORIES = frozenset({"반찬", "일품", "국&찌개", "밥"})

SOURCE = {
    "provider": "식품의약품안전처 식품안전나라",
    "dataset": "조리식품의 레시피 DB",
    "service": SERVICE,
    "terms": "이용 조건·출처 표시 방법 확인 필요",
}

# Cooking method (RCP_WAY2) → combination cooking_type suggestion.
METHOD_TO_TYPE = {
    "볶기": "볶음",
    "굽기": "구이",
    "찌기": "찜",
    "끓이기": "국",
    "튀기기": "기타",
    "기타": "기타",
}

# Allergen suggestions by ingredient-name keyword. Deliberately over-inclusive:
# every suggestion is reviewed by a person, and a missed allergen is worse.
ALLERGEN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "egg": ("달걀", "계란", "메추리알", "마요네즈", "노른자", "흰자"),
    "milk": ("우유", "생크림", "버터", "치즈", "요거트", "요구르트", "연유", "크림"),
    "soybean": (
        "두부",
        "대두",
        "콩가루",
        "콩나물",
        "날콩",
        "검은콩",
        "서리태",
        "메주",
        "콩국",
        "간장",
        "된장",
        "고추장",
        "쌈장",
        "두유",
        "유부",
        "청국장",
    ),
    "wheat": ("밀", "부침가루", "튀김가루", "빵", "국수", "소면", "만두피", "간장", "고추장"),
    "peanut": ("땅콩",),
    "buckwheat": ("메밀",),
    "mackerel": ("고등어",),
    "crab": ("꽃게", "게살", "게맛살", "대게", "킹크랩"),
    "shrimp": ("새우",),
    "pork": ("돼지", "베이컨", "햄", "삼겹", "목살", "소시지"),
    "peach": ("복숭아",),
    "tomato": ("토마토", "케첩", "케찹"),
    "walnut": ("호두",),
    "chicken": ("닭",),
    "beef": ("소고기", "쇠고기", "우둔", "양지", "차돌", "사태", "등심", "안심"),
    "squid": ("오징어",),
    "shellfish": ("조개", "바지락", "모시조개", "가리비", "재첩", "꼬막"),
    "oyster": ("굴",),
    "abalone": ("전복",),
    "mussel": ("홍합",),
    "pine_nut": ("잣",),
}

HIDDEN_WORDS = re.compile(r"다지|다져|다진|갈아|간 뒤|으깨|섞어|숨겨")
UNITS = (
    r"kg|g|ml|mL|L|cc|Tbsp|tsp|Ts|ts"
    r"|개|큰술|작은술|컵|장|마리|쪽|줄기|대|송이|봉지|모|톨|줌|알|뿌리|조각"
)
NUM = r"\d+(?:\.\d+)?(?:/\d+)?[½⅓⅔¼¾⅛]?|[½⅓⅔¼¾⅛]"
# "연두부 75g(3/4모)" — amount after the name, optional note in parentheses.
AMOUNT = re.compile(
    rf"^(?P<name>.+?)\s*(?P<num>{NUM})\s*(?P<unit>{UNITS})?\s*(?:\((?P<note>[^)]*)\))?$"
)
# "당근(20g)", "애호박(1/2개)", "오리고기(훈제오리 가슴살, 150g)" — amount in parentheses.
PAREN = re.compile(r"^(?P<name>[^()]+?)\s*\((?P<inner>[^()]*)\)$")
INNER_AMOUNT = re.compile(rf"(?:^|[\s,=])(?P<num>{NUM})\s*(?P<unit>{UNITS})?\s*$")
SERVINGS = re.compile(r"[\[(]?\s*(\d+)\s*인분\s*(?:기준)?\s*[\])]?")
BRACKET_GROUP = re.compile(r"^\[(?P<group>[^\]]+)\]\s*")
TAGS = re.compile(r"<[^>]+>")
FRACTIONS = {"½": 0.5, "⅓": 1 / 3, "⅔": 2 / 3, "¼": 0.25, "¾": 0.75, "⅛": 0.125}
VAGUE = ("약간", "적당량", "조금", "적당히")
BARE_GROUP_HEADERS = frozenset(
    {"재료", "주재료", "부재료", "추가 재료", "고명", "양념 재료", "소스 재료"}
)


def parse_number(text: str) -> float:
    """'1/2' → 0.5, '1½' → 1.5, '¼' → 0.25, '75' → 75."""
    tail = FRACTIONS.get(text[-1], 0.0) if text else 0.0
    head = text[:-1] if tail else text
    if not head:
        return round(tail, 4)
    if "/" in head:
        top, bottom = head.split("/", 1)
        return round(float(top) / float(bottom) + tail, 4)
    return round(float(head) + tail, 4)


STEP_PREFIX = re.compile(r"^\s*\d+\s*[.)]\s*")
STEP_SUFFIX = re.compile(r"(?<=[.!?。])\s*[a-z]$")


class ImportError_(RuntimeError):
    """Raised for API failures; the message never contains the key."""


# ---- fetching ---------------------------------------------------------------


def build_url(key: str, start: int, end: int, name: str | None = None) -> str:
    url = f"{BASE_URL}/{urllib.parse.quote(key)}/{SERVICE}/json/{start}/{end}"
    if name:
        url += "/RCP_NM=" + urllib.parse.quote(name)
    return url


def fetch_rows(key: str, start: int, end: int, opener=urllib.request.urlopen) -> list[dict]:
    rows: list[dict] = []
    for page_start in range(start, end + 1, PAGE_SIZE):
        page_end = min(end, page_start + PAGE_SIZE - 1)
        try:
            with opener(build_url(key, page_start, page_end), timeout=20) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # network/JSON errors: hide the URL (it holds the key)
            raise ImportError_(f"{SERVICE} {page_start}-{page_end}: {type(exc).__name__}") from None
        payload = body.get(SERVICE) or {}
        result = payload.get("RESULT") or {}
        if result.get("CODE") == "INFO-200":  # no more data
            break
        if result.get("CODE") != "INFO-000":
            raise ImportError_(f"{SERVICE} {page_start}-{page_end}: {result.get('CODE')}")
        rows.extend(payload.get("row") or [])
    return rows


# ---- parsing ------------------------------------------------------------------


def _split_items(line: str) -> list[str]:
    """Split on commas that are not inside parentheses."""
    items, depth, buf = [], 0, ""
    for ch in line:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            items.append(buf)
            buf = ""
        else:
            buf += ch
    items.append(buf)
    return [i.strip() for i in items if i.strip()]


def parse_ingredients(text: str, recipe_name: str) -> tuple[list[dict], int | None]:
    servings = None
    group = None
    out = []
    compact_name = re.sub(r"\s", "", recipe_name)
    for raw_line in TAGS.sub("\n", text or "").splitlines():
        line = raw_line.strip().lstrip("·●•-").strip()
        if not line:
            continue
        if m := SERVINGS.search(line):
            if servings is None:  # the first mention is the recipe's basis
                servings = int(m.group(1))
            line = SERVINGS.sub(" ", line, count=1).strip()
            line = re.sub(r"^재료\s*", "", line).strip()
        if m := BRACKET_GROUP.match(line):
            group, line = m.group("group").strip(), line[m.end() :].strip()
        if ":" in line:
            head, _, rest = line.partition(":")
            group, line = head.strip().lstrip("·●•").strip() or group, rest.strip()
        if not line:
            continue
        if re.sub(r"\s", "", line) == compact_name:
            continue  # first line often repeats the recipe name
        # Treat only known bare headers as groups; an ambiguous line may be a food.
        if line in BARE_GROUP_HEADERS:
            group = line
            continue
        for item in _split_items(line):
            out.append(_parse_item(item, group))
    return out, servings


def _parse_item(item: str, group: str | None) -> dict[str, Any]:
    entry = {"raw": item, "group": group, "name": item, "amount": None, "note": None}
    if m := AMOUNT.match(item):
        entry["name"] = m.group("name").strip()
        entry["amount"] = {"value": parse_number(m.group("num")), "unit": m.group("unit")}
        entry["note"] = m.group("note")
    elif m := PAREN.match(item):
        entry["name"] = m.group("name").strip()
        inner = m.group("inner").strip()
        if a := INNER_AMOUNT.search(inner):
            entry["amount"] = {"value": parse_number(a.group("num")), "unit": a.group("unit")}
            rest = inner[: a.start()].strip(" ,")
            entry["note"] = rest or None
        else:
            entry["note"] = inner or None
    elif suffix := next((v for v in VAGUE if item.endswith(v)), None):
        entry["name"] = item[: -len(suffix)].strip() or item
        entry["note"] = suffix
    return entry


def suggest_allergens(name: str) -> list[str]:
    return sorted(
        code for code, words in ALLERGEN_KEYWORDS.items() if any(w in name for w in words)
    )


def parse_steps(row: dict[str, Any]) -> list[dict[str, Any]]:
    steps = []
    for i in range(1, 21):
        text = (row.get(f"MANUAL{i:02d}") or "").strip()
        if not text:
            continue
        text = STEP_SUFFIX.sub("", STEP_PREFIX.sub("", text)).strip()
        steps.append({"no": len(steps) + 1, "source_no": i, "text": text})
    return steps


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_draft(row: dict[str, Any], catalog: Catalog, fetched_on: dt.date) -> dict[str, Any]:
    name = (row.get("RCP_NM") or "").strip()
    ingredients, servings = parse_ingredients(row.get("RCP_PARTS_DTLS", ""), name)
    unmatched = []
    for ing in ingredients:
        ing["ingredient_id"] = catalog.id_for_name(ing["name"])
        if ing["ingredient_id"] is None:
            unmatched.append(ing["name"])
        ing["suggested_allergens"] = suggest_allergens(ing["name"])
    steps = parse_steps(row)
    hidden = [s["no"] for s in steps if HIDDEN_WORDS.search(s["text"])]
    allergens = sorted({a for ing in ingredients for a in ing["suggested_allergens"]})
    return {
        "draft_id": f"FS-{row.get('RCP_SEQ')}",
        "status": "draft",
        "source": {**SOURCE, "rcp_seq": row.get("RCP_SEQ"), "fetched_on": fetched_on.isoformat()},
        "name": name,
        "category": row.get("RCP_PAT2"),
        "method": row.get("RCP_WAY2"),
        "suggested_cooking_type": METHOD_TO_TYPE.get(row.get("RCP_WAY2"), "기타"),
        "servings_in_source": servings,
        "ingredients": ingredients,
        "steps": steps,
        "nutrition_per_serving": {
            "kcal": _number(row.get("INFO_ENG")),
            "carbohydrate_g": _number(row.get("INFO_CAR")),
            "protein_g": _number(row.get("INFO_PRO")),
            "fat_g": _number(row.get("INFO_FAT")),
            "sodium_mg": _number(row.get("INFO_NA")),
        },
        "tip": (row.get("RCP_NA_TIP") or "").strip() or None,
        "review": {
            "suggested_allergens": allergens,
            "allergens_confirmed": False,
            "steps_mixing_or_mincing": hidden,
            "unmatched_ingredients": unmatched,
            "servings_unknown": servings is None,
            "todo": [
                "주재료 분류(main_category) 정하기",
                "공통 준비와 분리 지점 정하기",
                "어른·아이 마무리와 인원별 분량",
                "도전 채소 옵션(섞거나 다지면 아이에게 알리는 방법 awareness 포함)",
                "가전 조건",
                "알레르기·가공품 확인",
                "R3·R5 조리 검수",
            ],
        },
    }


def drafts_from_rows(
    rows: list[dict[str, Any]],
    catalog: Catalog | None = None,
    fetched_on: dt.date | None = None,
    dinner_only: bool = True,
) -> list[dict[str, Any]]:
    catalog = catalog or load_catalog(include_imported=False)  # map onto the reviewed master only
    fetched_on = fetched_on or dt.date.today()
    drafts: dict[str, dict[str, Any]] = {}
    for row in rows:
        if dinner_only and row.get("RCP_PAT2") not in DINNER_CATEGORIES:
            continue
        seq = str(row.get("RCP_SEQ"))
        drafts.setdefault(seq, to_draft(row, catalog, fetched_on))  # API may repeat rows
    return sorted(drafts.values(), key=lambda d: int(d["source"]["rcp_seq"] or 0))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int, default=100)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--all-categories", action="store_true", help="후식 등도 포함")
    args = parser.parse_args(argv)
    key = os.environ.get("FOODSAFETY_API_KEY")
    if not key:
        print("FOODSAFETY_API_KEY 환경 변수가 필요합니다.", file=sys.stderr)
        return 2
    rows = fetch_rows(key, args.start, args.end)
    drafts = drafts_from_rows(rows, dinner_only=not args.all_categories)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(drafts, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"rows={len(rows)} drafts={len(drafts)} → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
