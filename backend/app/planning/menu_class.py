"""Menu facts for the list (#316): course, role, cooking method, main ingredient.

Facts, not judgments: nothing here scores a recommendation.

Main/side (``course``), decided by code in this order (sources on #316):

1. 식품안전나라 RCP_PAT2 '일품'·'밥' (one dish) → main. 어린이급식관리지원센터 menus
   serve 일품·국·부찬·김치 on one-dish days, so the dish takes the 주찬 place.
   A 국-type recipe named …떡국·수제비·칼국수·국밥·만둣국 is a staple (one dish), not a 국,
   whatever its RCP_PAT2 category. 식약처 식품영양성분 DB (K-FIND) files 떡국·수제비·
   칼국수 under 면 및 만두류 and 국밥 under 밥류 (갈비탕·곰탕·삼계탕·설렁탕 stay 국 및
   탕류); 한국민족문화대백과 '면상' serves 국수·떡국·만둣국 instead of rice with no 국
   beside them, and '향토음식' lists 떡국·수제비·칼국수·국밥 as 주식류. It also fills the 국 place.
2. 밑반찬 (장조림·자반·장아찌·젓갈·마른 반찬, ``keep``) → side. 만개의레시피 lists
   밑반찬 apart from 메인반찬; meaning from 한국민족문화대백과 '밑반찬'.
3. 김치 (김치·깍두기·동치미·겉절이·섞박지·소박이) → side: its own place in a meal.
4. RCP_PAT2 국&찌개 → side (#339 PM decision, option A): 어린이급식관리지원센터 meals are
   밥·국·주찬·부찬·김치, so 국 has its own place apart from 주찬. A soup served as a whole
   meal (갈비탕·닭곰탕) becomes main only through a person-confirmed ``one_bowl`` check.
5. Otherwise: the main ingredient (heaviest row that is not seasoning,
   water or stock-only) is meat, fish, seafood, egg or tofu → main, else side. 급식 주찬
   is the protein dish and 부찬 the vegetable dish. Cooking liquids (우유·주스·즙·생크림)
   are left out like water, and rows of one protein kind count together (돼지고기 +
   쇠고기 in 떡갈비). A salad whose main ingredient is whole beans (완두콩·병아리콩, not
   두부·콩고기) is a side: school and cafeteria menus serve it beside a separate 주찬.
   2 reads only the dish after "와 "·"곁들인 " (매실장아찌와 과메기구이).

``role`` keeps the dish kind: one_dish, soup (RCP_PAT2 국&찌개), kimchi, or main/side
for the rest.

Role checks in ``reviews/menu_role_checks.json`` (#339) apply to one menu version.
``not_dinner`` (snack or baby food) sets ``dinner: false`` for both AI-drafted
``candidate`` and person-checked ``confirmed`` records. ``one_bowl`` → main and
``side_use`` → side require ``confirmed`` (``reviewed_by`` R1~R6, a different
``cross_checked_by`` R2·R5, and ``reviewed_on``).

Ingredient kinds come from ``reviews/ingredient_kind.json`` (name rules,
then an AI estimate for the rest). When no row has a weight, an AI-picked
``main_ingredient_id`` in the record is used instead.

AI facts in ``reviews/menu_class.json``: ``cuisine``, ``vegetables`` (form·position·
step) and ``stock_only_ids``. They are one-model estimates, never a person's review,
and apply only to the exact content they read (same hash as ``ai_review``).
"""

import datetime as dt
import json
import re
from functools import cache
from typing import Any

from app.planning.catalog import CROSS_CHECKER_IDS, DATA_DIR, REVIEWER_IDS, CatalogError

MENU_CLASS = DATA_DIR / "reviews" / "menu_class.json"
ROLE_CHECKS = DATA_DIR / "reviews" / "menu_role_checks.json"
CHECK_KINDS = ("one_bowl", "side_use", "not_dinner")
CHECK_PERSON_FIELDS = ("reviewed_by", "cross_checked_by", "reviewed_on")
INGREDIENT_KIND = DATA_DIR / "reviews" / "ingredient_kind.json"
ROLES = ("one_dish", "main", "soup", "side", "kimchi", "unknown")
COURSES = ("main", "side")
COOK_METHODS = ("국·탕", "찌개·전골", "볶음", "조림", "구이·전", "무침·나물", "찜", "기타")
MAIN_INGREDIENTS = ("고기", "해산물", "달걀·두부", "채소", "기타")
CUISINES = ("한식", "양식", "중식", "일식", "동남아", "퓨전", "기타")
FORMS = ("whole", "cut", "minced", "ground")
POSITIONS = ("separate", "on_top", "mixed", "main")
SOURCE_CATEGORIES = ("반찬", "국&찌개", "일품", "밥", "후식", "기타")
PERSON_FIELDS = frozenset({"reviewed_by", "cross_checked_by"})
REQUIRED = (
    "combo_id",
    "version",
    "content_sha256",
    "method",
    "model",
    "date",
    "source_category",
    "cuisine",
)

# Ingredient kind → main-ingredient filter value. Protein kinds make a 주찬 (main).
KIND_GROUPS = {
    "육류": "고기",
    "가공육": "고기",
    "생선": "해산물",
    "해산물": "해산물",
    "어묵": "해산물",
    "달걀": "달걀·두부",
    "두부·콩": "달걀·두부",
    "채소": "채소",
    "버섯": "채소",
    "해조류": "채소",
}
PROTEIN_GROUPS = frozenset({"고기", "해산물", "달걀·두부"})
NOT_MAIN_KINDS = frozenset({"양념·기름", "물·육수"})
KEEP = re.compile(r"장조림|자반|장아찌|절임|젓갈|멸치.*볶음|진미채|부각|무말랭이")
# 매실장아찌와 과메기구이 is 과메기구이: KEEP reads only the dish after "와 "·"곁들인 ".
SIDE_PART = re.compile(r"와 |곁들인 ")
# Cooking liquids, like 물·육수: 오렌지주스 200 g is not the main of 닭가슴살 스테이크.
# shortcut: exact names; test_every_shipped_liquid_name_is_listed fails on a new one.
LIQUIDS = frozenset(
    "우유|저지방우유|두유|무가당 두유|검은콩 두유|검은콩두유|생크림|크림|휘핑크림|화이트크림|"
    "코코넛 밀크|코코넛밀크|오렌지주스|오렌지 주스|사과주스|사과쥬스|당근주스|포도주스|"
    "파인애플주스|석류주스|레몬주스|레몬쥬스|라임주스|레몬즙|배즙|사과즙|오렌지즙|귤즙|"
    "석류즙|양파즙|마늘즙|생강즙|시금치우유 소스".split("|")
)
# 완두콩·병아리콩 샐러드 is served beside a separate 주찬 (주덕초 2025-05-14 한우안심
# 찹스테이크 + 완두콩샐러드, KAIST 2026-10-15 소시지오므라이스 + 병아리콩샐러드).
WHOLE_BEAN = re.compile(
    r"(콩알?|대두|백태)$|^(서리태|검정콩\(서리태\))$"
)  # not 두부·유부·콩비지·콩고기
STAPLE_SOUP = re.compile(r"(떡국|수제비|칼국수|국밥|만둣국|만두국)$")


def is_staple_soup(combo: dict[str, Any]) -> bool:
    """Rule 1 staple: a 국-type recipe whose name ends in 떡국·수제비 etc. (not 찜)."""
    return combo.get("cooking_type") == "국" and bool(STAPLE_SOUP.search(combo["name"]))


KIMCHI = re.compile(r"김치|깍두기|동치미|겉절이|섞박지|소박이")
# Dishes cooked with kimchi (김치볶음, 김치전, 백김치조림) are not kimchi.
NOT_KIMCHI = re.compile(r"찌개|전골|볶음|구이|조림|찜|전$|부침|말이|롤|샐러드")
# Checked in order on the menu name; the first match wins.
NAME_METHODS = (
    ("찌개·전골", re.compile(r"찌개|전골")),
    ("무침·나물", re.compile(r"무침|나물|생채|겉절이|초절임|냉채|샐러드|초회|소박이")),
    ("조림", re.compile(r"조림")),
    ("볶음", re.compile(r"볶음|복음|볶이|잡채|두루치기")),
    ("찜", re.compile(r"찜")),
    (
        "구이·전",
        re.compile(r"구이|부침|스테이크|떡갈비|까스|가스|커틀렛|튀김|강정|지짐|전(?:$|[\s,&과와])"),
    ),
)
COOKING_TYPE_METHODS = {"구이": "구이·전", "볶음": "볶음", "찜": "찜"}


@cache
def ingredient_kinds() -> dict[str, str]:
    """ingredient_id → kind from ``reviews/ingredient_kind.json`` (empty if missing)."""
    if not INGREDIENT_KIND.exists():
        return {}
    return {r["ingredient_id"]: r["kind"] for r in json.loads(INGREDIENT_KIND.read_text("utf-8"))}


def _weight(row: dict[str, Any]) -> float | None:
    amount = row.get("amount") or {}
    fixed = amount.get("fixed") or amount.get("per_person") or amount.get("adult")
    if amount.get("unit") in ("g", "ml") and isinstance(fixed, dict):
        return fixed.get("max") or fixed.get("min")
    return None


def main_ingredient(
    combo: dict[str, Any], record: dict[str, Any], kinds: dict[str, str]
) -> tuple[str | None, str]:
    """(ingredient_id, basis): the heaviest row that is not seasoning, water, a cooking
    liquid (``LIQUIDS``) or stock-only. Rows of one protein kind count together, so
    돼지고기 50 g + 쇠고기 30 g (육류 80 g) outweigh 가래떡 60 g in 떡갈비찜.

    ``basis`` is ``weight``, or ``ai_estimate`` from the record's ``main_ingredient_id``
    when weights cannot decide: no such row has a g·ml weight, or a row is counted
    (대하 4마리, 시금치 1/2단; also a protein in 적당량) and would drop out of the comparison.
    A tie goes to the earlier row. (None, "none") when neither is known.
    """
    skip = set(record.get("stock_only_ids", []))
    rows, liquids, unweighed = [], [], False
    for row in combo["ingredients"]:
        iid = row["ingredient_id"]
        if iid in skip or kinds.get(iid) in NOT_MAIN_KINDS:
            continue
        weight = _weight(row)
        if row["name"] in LIQUIDS:
            liquids += [(weight, iid)] if weight else []
        elif weight:
            rows.append((weight, iid))
        elif "fixed" in row["amount"] or KIND_GROUPS.get(kinds.get(iid)) in PROTEIN_GROUPS:
            unweighed = True
    rows = rows or liquids  # a liquid only when nothing else is weighed (감자냉채)
    named = _named_protein(combo, kinds)
    if (unweighed or not rows) and record.get("main_ingredient_id"):
        main = record["main_ingredient_id"]
        return (named, "name") if named and not _in_name(combo, main) else (main, "ai_estimate")
    if not rows:
        return (named, "name") if named else (None, "none")
    totals: dict[str, float] = {}
    for weight, iid in rows:
        if KIND_GROUPS.get(kinds.get(iid)) in PROTEIN_GROUPS:
            totals[kinds[iid]] = totals.get(kinds[iid], 0) + weight
    # Protein rows score their kind total; the earlier row wins a tie, then the
    # heaviest real row of the winning kind is the id.
    scored = [(totals.get(kinds.get(iid), w), iid) for w, iid in rows]
    best = max(sc for sc, _ in scored)
    top = next(iid for sc, iid in scored if sc == best)
    kind = kinds.get(top)
    same = [(w, iid) for w, iid in rows if kind in totals and kinds.get(iid) == kind]
    main = max(same, key=lambda r: r[0])[1] if same else top
    return (named, "name") if named and not _in_name(combo, main) else (main, "weight")


def _squash(text: str) -> str:
    return "".join(text.split())


# How a recipe row names the food it cuts, not a different food: "다진 쇠고기" is the
# 쇠고기 of 쇠고기표고찜, and 소고기·쇠고기 are one word (표준국어대사전 복수 표준어).
_CUT_PREFIX = re.compile(r"^(다진|갈은|곱게다진)")


def _food_word(text: str) -> str:
    return _CUT_PREFIX.sub("", _squash(text)).replace("쇠고기", "소고기")


def _in_name(combo: dict[str, Any], iid: str) -> bool:
    row = next((r for r in combo["ingredients"] if r["ingredient_id"] == iid), None)
    return bool(row) and _food_word(row["name"]) in _food_word(combo["name"])


def _named_protein(combo: dict[str, Any], kinds: dict[str, str]) -> str | None:
    """The protein the dish is named after, earliest in the name (삼치튀김 → 삼치, not
    the heavier 계란 of its batter and sauce). Korean dish names are 주재료 + 조리법
    (한식 메뉴 외국어 표기 길라잡이, 한식재단·문화체육관광부 2014). A protein only in a
    sauce (참치두부쌈장, 두유소스), a cooking liquid or a whole bean does not count."""
    full, found = _food_word(combo["name"]), []
    for row in combo["ingredients"]:
        iid, name = row["ingredient_id"], _food_word(row["name"])
        if (
            KIND_GROUPS.get(kinds.get(iid)) not in PROTEIN_GROUPS
            or row["name"] in LIQUIDS
            or name == "두유"
            or name not in full
            or _is_whole_bean(combo, iid, kinds)
            or re.search(re.escape(name) + r"[가-힣]{0,4}(소스|드레싱|쌈장)", full)
        ):
            continue
        found.append((full.index(name), iid))
    return min(found)[1] if found else None


def _is_whole_bean(combo: dict[str, Any], iid: str | None, kinds: dict[str, str]) -> bool:
    row = next((r for r in combo["ingredients"] if r["ingredient_id"] == iid), None)
    return bool(row) and kinds.get(iid) == "두부·콩" and bool(WHOLE_BEAN.search(row["name"]))


def classify(
    combo: dict[str, Any], record: dict[str, Any], kinds: dict[str, str]
) -> dict[str, Any]:
    """Course, role, cooking method, main ingredient and ``keep`` by the rules above."""
    name = combo["name"]
    category = record["source_category"]
    main_id, basis = main_ingredient(combo, record, kinds)
    group = KIND_GROUPS.get(kinds.get(main_id or ""), "기타") if main_id else "기타"
    keep = bool(KEEP.search(SIDE_PART.split(name)[-1]))
    if category in ("일품", "밥") or is_staple_soup(combo):
        role, course = "one_dish", "main"
    elif KIMCHI.search(name) and category != "국&찌개" and not NOT_KIMCHI.search(name):
        role, course = "kimchi", "side"
    elif category == "국&찌개":
        role, course = "soup", "side"
    else:
        bean_salad = "샐러드" in name and _is_whole_bean(combo, main_id, kinds)
        course = "side" if keep or bean_salad or group not in PROTEIN_GROUPS else "main"
        role = "soup" if category == "국&찌개" else course
    if category == "국&찌개" or is_staple_soup(combo):
        method = "찌개·전골" if re.search(r"찌개|전골", name) else "국·탕"
    elif category == "밥":  # 콩나물밥 is rice, not 나물
        method = COOKING_TYPE_METHODS.get(combo.get("cooking_type"), "기타")
    else:
        method = next((m for m, rx in NAME_METHODS if rx.search(name)), None)
        method = method or COOKING_TYPE_METHODS.get(combo.get("cooking_type"), "기타")
    return {
        "course": course,
        "role": role,
        "cooking_method": method,
        "main_ingredient": group,
        "main_ingredient_id": main_id,
        "main_ingredient_basis": basis,
        "keep": keep,
    }


def _problems(record: dict[str, Any]) -> list[str]:
    """Format problems, checked for every record whether or not its menu still matches."""
    problems = [key for key in REQUIRED if not record.get(key)]
    problems += sorted(PERSON_FIELDS & record.keys())
    if record.get("method") != "ai_estimate":
        problems.append("method")
    if record.get("source_category") not in SOURCE_CATEGORIES:
        problems.append("source_category")
    if record.get("cuisine") not in CUISINES:
        problems.append("cuisine")
    for veg in record.get("vegetables", []):
        if veg.get("form") not in FORMS or veg.get("position") not in POSITIONS:
            problems.append(f"vegetable {veg.get('ingredient_id')}")
    return problems


def _listed_ids(record: dict[str, Any]) -> set[str]:
    listed = [v.get("ingredient_id") for v in record.get("vegetables", [])]
    listed += record.get("stock_only_ids", [])
    if record.get("main_ingredient_id"):
        listed.append(record["main_ingredient_id"])
    return set(listed)


def _check_problems(check: dict[str, Any], today: dt.date) -> list[str]:
    keys = ("combo_id", "version", "content_sha256", "kind", "status", "evidence")
    problems = [key for key in keys if not check.get(key)]
    if check.get("kind") not in CHECK_KINDS:
        problems.append("kind")
    if not all(
        isinstance(e, dict) and e.get("source") and e.get("text")
        for e in check.get("evidence") or []
    ):
        problems.append("evidence")
    if check.get("status") == "candidate":
        # A draft never carries a person's name: it would read as a person's check.
        problems += [key for key in CHECK_PERSON_FIELDS if key in check]
    elif check.get("status") == "confirmed":
        author, checker = check.get("reviewed_by"), check.get("cross_checked_by")
        if author not in REVIEWER_IDS:
            problems.append("reviewed_by")
        if checker not in CROSS_CHECKER_IDS or checker == author:
            problems.append("cross_checked_by")
        try:
            if dt.date.fromisoformat(check.get("reviewed_on")) > today:
                problems.append("reviewed_on_future")
        except (TypeError, ValueError):
            problems.append("reviewed_on")
    else:
        problems.append("status")
    return problems


def confirmed_checks(
    checks: list[dict[str, Any]], today: dt.date | None = None
) -> dict[tuple[str, int, str], dict[str, Any]]:
    """Index confirmed checks and candidate dinner holds; reject malformed or duplicate checks."""
    found = {}
    for check in checks:
        if problems := _check_problems(check, today or dt.date.today()):
            raise CatalogError(f"menu_role_checks {check.get('combo_id')}: {problems}")
        key = (check["combo_id"], check["version"], check["content_sha256"])
        if key in found:
            raise CatalogError(f"menu_role_checks {check['combo_id']}: two checks")
        found[key] = check
    return {
        key: check
        for key, check in found.items()
        if check["status"] == "confirmed" or check["kind"] == "not_dinner"
    }


def apply_check(facts: dict[str, Any], check: dict[str, Any] | None) -> dict[str, Any]:
    """The rule's facts with a confirmed check or candidate dinner hold applied."""
    facts = {**facts, "dinner": True}
    if check is None:
        return facts
    confirmed = check["status"] == "confirmed"
    if not confirmed and check["kind"] != "not_dinner":
        return facts
    if check["kind"] == "one_bowl":
        facts["course"] = "main"
    elif check["kind"] == "side_use":
        facts["course"] = "side"
    else:
        facts["dinner"] = False
    fields = ("kind", "evidence", "status")
    if confirmed:
        fields += CHECK_PERSON_FIELDS
    facts["role_check"] = {k: check[k] for k in fields}
    return facts


def attach_menu_classes(
    combos: list[dict[str, Any]],
    records: list[dict[str, Any]],
    base_hashes: dict[tuple[str, int], str],
    kinds: dict[str, str] | None = None,
    checks: list[dict[str, Any]] | None = None,
) -> None:
    """Give each menu its ``menu_class`` with a matching confirmed check or dinner hold.
    A record from ``menu_class.json`` whose hash no longer
    matches (changed content or version, or no such menu) is ignored before its
    ingredient IDs are read; an incomplete one, one with a person field, or a matching
    one naming an ingredient the menu lacks stops loading."""
    by_key = {(c["combo_id"], c["version"]): c for c in combos}
    if checks is None:
        checks = json.loads(ROLE_CHECKS.read_text("utf-8")) if ROLE_CHECKS.exists() else []
    applicable = confirmed_checks(checks)
    for record in records:
        key = (record.get("combo_id"), record.get("version"))
        combo = by_key.get(key)
        if problems := _problems(record):
            raise CatalogError(f"menu_class {record.get('combo_id')}: {problems}")
        if combo is None or base_hashes.get(key) != record["content_sha256"]:
            continue
        if not _listed_ids(record) <= {r["ingredient_id"] for r in combo["ingredients"]}:
            raise CatalogError(f"menu_class {record['combo_id']}: ['unknown ingredient']")
        combo["menu_class"] = (
            {k: record.get(k, []) for k in ("cuisine", "vegetables", "stock_only_ids")}
            | {"basis": "ai_estimate", "model": record["model"], "date": record["date"]}
            | apply_check(
                classify(combo, record, ingredient_kinds() if kinds is None else kinds),
                applicable.get((*key, record["content_sha256"])),
            )
        )


def vegetable_forms(combo: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """ingredient_id → {form, position, step}; stock-only rows map to ``{"stock_only": True}``."""
    facts = combo.get("menu_class") or {}
    forms = {
        v["ingredient_id"]: {k: v[k] for k in ("form", "position", "step") if k in v}
        for v in facts.get("vegetables", [])
    }
    forms.update({iid: {"stock_only": True} for iid in facts.get("stock_only_ids", [])})
    return forms
