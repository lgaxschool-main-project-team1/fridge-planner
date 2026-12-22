"""Reviewed combinations (검수 조합) and the ingredient master.

The JSON files under ``data/`` are the R3 seed until R6 loads them into MySQL.

Publication policy: for each combo_id only the highest version counts. It is
searchable when its status is in the allowed statuses (production: verified).
A retired or newer candidate version therefore hides older verified versions.
A combination marked ``verified`` must carry cooking evidence, or loading fails.

Dinner recommendation pool (``ONEEAT_DINNER_REVIEWED_MENUS``, default off):
off offers the latest ``verified`` menus only (#239). On, approved by the PM for the
12/14 submission and the team beta, also offers main-course menus with a complete
team data review (seed and converted recipes, the same review rule as the menu list
API). It never marks a menu cooked or ``verified``; allergy and label checks are
unchanged.
"""

import copy
import datetime as dt
import hashlib
import json
import os
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

from app.planning import allergens, display_fixes

# Family-only matching. These terms never merge inventory or allergen codes.
_SCALLIONS = {
    "파",
    "다진파",
    "파다진것",
    "파채",
    "골파",
    "실파",
    "다진실파",
    "부추또는실파",
    "대파",
    "다진대파",
    "깐대파",
    "대파흰부분",
    "대파뿌리",
    "쪽파",
    "다진쪽파",
}
# Substrings here would match unrelated foods (무염버터, 콩나물, 양송이버섯).
_WHOLE_NAMES = {
    "무": {
        "무우",
        "무말랭이",
        "불린무말랭이",
        "조선무",
        "쌈무",
        "무장아찌",
        "무청",
        "무순",
        "삶은무청시래기",
        "무청시래기불린것",
        "불린무청시래기",
        "열무",
        "열무김치",
    },
    "물": {
        "찬물",
        "얼음물",
        "미지근한물",
        "물필요량",
        "소금물용물",
        "소금물",
        "물전분",
        "물녹말",
        "녹말물",
        "절임물",
        "쌀뜨물",
        "녹차우린물",
        "다시마물",
        "다시물",
        "오미자물",
    },
    "갓": set(),
    "쑥": {"쑥가루"},
    "송이버섯": set(),
    "밥(지은것)": {"밥", "귀리밥", "찬밥", "오곡밥", "쌀밥", "현미밥", "잡곡밥", "찹쌀현미밥"},
    "대파": _SCALLIONS,
    "쪽파": _SCALLIONS,
    "파": _SCALLIONS,
    "실파": _SCALLIONS,
}
_FAMILY_TERMS = {
    "다진마늘": ("마늘",),
    "소면(건면)": ("소면",),
    "후추": ("후춧가루",),
    "카레가루(순한맛)": ("카레가루", "커리가루", "커리파우더"),
    "양송이버섯": ("양송이",),
    "셀러리": ("샐러리",),
    "소고기등심": ("쇠고기등심", "소등심"),
    "양배추": ("적채",),
    "적양배추": ("적채",),
    "새송이버섯": ("새송이",),
    "닭다리살": ("닭다릿살",),
    "주키니": ("쥬키니", "돼지호박"),
    "양파": ("레드어니언",),
    "적양파": ("레드어니언",),
    "표고버섯": ("표고",),
    "느타리버섯": ("느타리",),
    "팽이버섯": ("팽이",),
    "배추": ("배춧잎", "김치", "묵은지"),
    "소금": ("천일염",),
    "돼지고기앞다리살": ("돼지고기전지",),
    "루콜라": ("루꼴라",),
    "비타민채": ("비타민",),
    "머위": ("머윗대",),
    "대추방울토마토": ("방울토마토",),
    "배추김치": ("김치", "묵은지"),
    "식용유": ("튀김기름", "콩기름", "식물성기름", "대두유"),
    "진간장": ("간장",),
    "국간장": ("간장",),
}

DATA_DIR = Path(__file__).parent / "data"

# Products mixed from several ingredients: what is inside differs by brand, so our list of
# known allergens cannot be complete. Plain 간장·된장·치즈·식초 are left to the usual label check.
MIXED_PRODUCT = re.compile(
    r"소스|육수|국물(?!용)|다시물|장국|스톡|다시다|다시팩|조미료|맛선생|시즈닝|가람마살라|"
    r"머스[타터]|연겨자|드레싱|드래싱|케첩|케찹|마요|쌈장|두반장|해선장|양념|맛간장|어간장|"
    r"노두유|카레|^커리|햄|소시지|베이컨|살라미|스팸|어묵|맛살(?!조개)|크래미|만두|춘권피|족발|"
    r"장조림|장아찌|젓|잼|쨈|땅콩버터|빵|바게트|크루통|크러스트|떡(?!갈비)|증편|김치|김칫|묵은지|"
    r"석박지|동치미|겉절이|락교|쌈무|피클|절임물|통조림|캔|참치|훈제|[스수]프$|튀김가루|부침가루|"
    r"허브소금|맛소금|마늘소금|미숫가루|또띠|라면|맛술|미림|미향|요리당|데미글라스|화이트크림|"
    r"발사믹크[림레]|콩고기|생선살|다짐육|건포도|말린 자두|건조체리|크[랜렌]베리"
)

DINNER_REVIEWED_MENUS_ENV = "ONEEAT_DINNER_REVIEWED_MENUS"
# Marks a challenge option added by ``challenge_defaults`` rather than the menu data.
SHARED_CHALLENGE_SOURCE = "shared_separate_on_plate"

# Seasonings a photo cannot track. They are assumed on hand but still need a
# confirmed product label when processed.
PANTRY = frozenset(
    {
        "water",
        "salt",
        "sugar",
        "pepper",
        "oil",
        "sesame_oil",
        "soy_sauce",
        "soup_soy_sauce",
        "gochujang",
        "gochugaru",
        "garlic",
        # The same seasonings under the imported recipes' names (후추 → 후춧가루).
        "fs_a305125e39",  # 후춧가루
        "fs_dfb363998a",  # 다진마늘
        "fs_8fa0b84c3f",  # 마늘다진것
        "fs_6308e121ef",  # 간 마늘
        "fs_152e3c8c93",  # 간장
        "fs_d8b0fdb76b",  # 굵은 고춧가루
        "fs_f3348edb1f",  # 고운 고춧가루
        "fs_a07e7f34e6",  # 고운고춧가루
        "fs_0b271859c0",  # 고운 소금
        "fs_dd36686435",  # 굵은소금
        "fs_1b44ba3f65",  # 찬물
        "fs_c83861e42f",  # 저염간장
        "fs_b73e18e764",  # 저염 간장
        "fs_cc08c46feb",  # 저염진간장
        "fs_1ffb656232",  # 흰후추
        "fs_62f57db114",  # 흰 후추
        "fs_d5852e438d",  # 흰 후춧가루
        "fs_a4f3461e67",  # 흰후춧가루
        "fs_54cad159ef",  # 백후추
        "fs_186368973b",  # 백후춧가루
        "fs_8217f9a973",  # 통후추
        "fs_62cc4428bb",  # 부순 통후추
        "fs_b38ef37237",  # 황설탕
        "fs_37e8d44952",  # 흑설탕
        "fs_51c457a79e",  # 저염소금
        "fs_0bcedef7ba",  # 볶은소금
        "fs_3fa60df698",  # 맛소금
        # Kitchen seasonings, sauces, oils and coating powders a fridge photo does not
        # show (#501 R2): counted, they let a menu with few rows win the stock share.
        "fs_ef7f61f28e",  # 식초
        "fs_fc61a61311",  # 발사믹식초
        "fs_766fcde813",  # 통깨
        "fs_55a185a41a",  # 깨소금
        "fs_faa27f14e2",  # 참깨
        "fs_77db475980",  # 깨
        "fs_747fb2b569",  # 검은깨
        "fs_fb9bbebbd9",  # 올리고당
        "fs_ee4b13ad86",  # 물엿
        "fs_0f686b5833",  # 꿀
        "fs_c827d8b0cb",  # 맛술
        "fs_a0be9ba253",  # 미림
        "fs_d2f2130615",  # 청주
        "fs_4f48154fcd",  # 정종
        "fs_cd25e42cd2",  # 매실액
        "fs_641e9ce9fc",  # 매실청
        "fs_06687ce599",  # 맛간장
        "fs_e5f9525e32",  # 함초소금
        "fs_5ab8e986ca",  # 들기름
        "fs_5cb86da04f",  # 튀김기름
        "fs_15d4748979",  # 콩기름
        "fs_08ec136a44",  # 굴소스
        "fs_c24465c47c",  # 토마토케첩
        "fs_679cd7b192",  # 케첩
        "fs_7fd81b7ebb",  # 마요네즈
        "fs_8eea9ae90e",  # 머스터드
        "fs_c56d79d568",  # 연겨자
        "fs_a15a2872a6",  # 파슬리가루
        "fs_7ba0bfa9a5",  # 전분
        "fs_7af46212bc",  # 녹말
        "fs_db0766e604",  # 녹말가루
        "fs_c742643359",  # 감자전분
        "fs_0c112edd85",  # 물전분
        "fs_4cadbb6031",  # 튀김가루
        "fs_3c424036cb",  # 부침가루
        "fs_f5feb9a8d6",  # 빵가루
        "fs_225daa3344",  # 국물용 멸치
        "fs_5d7e124165",  # 다시마
        "fs_f317532b30",  # 실고추
    }
)

# The same food under another recipe ID, for matching the parent's fridge only: the
# parent registers 달걀, many recipes say 계란. Only spelling or cutting differs and the
# allergens are equal; allergy, label and recipe IDs stay as they are.
SAME_FOOD = {
    "fs_01622928ec": "egg",  # 계란 → 달걀
    "fs_048ecca29e": "fs_b6555d8ecf",  # 참치캔 → 참치(둘 다 통조림 가공품, 참치죽의 참치통조림)
    "fs_a7b16986fb": "fs_bb59b3a988",  # 쇠고기 → 소고기
    "fs_4cbc9d0de6": "fs_800f37ab97",  # 다진소고기 → 다진 소고기
    "fs_1060d8e4f3": "fs_800f37ab97",  # 다진쇠고기 → 다진 소고기
    "fs_7f1feab0ed": "fs_800f37ab97",  # 다진 쇠고기 → 다진 소고기
    "fs_be42b49a86": "fs_800f37ab97",  # 갈은 소고기 → 다진 소고기
    "fs_0cd0f26f0f": "fs_800f37ab97",  # 간 쇠고기 → 다진 소고기
    "fs_fbd05cfc3a": "fs_e860b18e27",  # 다진돼지고기 → 다진 돼지고기
    "fs_bc065ef1ef": "fs_e860b18e27",  # 갈은 돼지고기 → 다진 돼지고기
    "fs_fb3ee291d1": "fs_e860b18e27",  # 간 돼지고기 → 다진 돼지고기
    "fs_4b2aa41cc6": "fs_26cfa6b52c",  # 닭고기살 → 닭고기
    "fs_2a96a4c86c": "fs_26cfa6b52c",  # 닭살 → 닭고기
    "fs_11b04a9b24": "onion",  # 양파다진것 → 양파
    "fs_1ac051a054": "onion",  # 다진양파 → 양파
    "fs_b8011ffa90": "onion",  # 다진 양파 → 양파
    "fs_a367777982": "onion",  # 깐양파 → 양파
    "fs_c4c579d4a0": "onion",  # 채 썬 양파 → 양파
    "fs_e780d14a3b": "carrot",  # 다진 당근 → 당근
    "fs_2eb29fa3be": "green_onion",  # 깐대파 → 대파
    "fs_74a8c9251d": "green_onion",  # 다진 대파 → 대파
    "fs_c9880322fb": "green_onion",  # 다진대파 → 대파
    "fs_4c537d1314": "green_onion",  # 파 → 대파
    "fs_00ca01814f": "green_onion",  # 다진파 → 대파
    "fs_6eb927a3da": "green_onion",  # 다진 파 → 대파
    "fs_61afdba036": "green_onion",  # 파다진것 → 대파
    "fs_729784d5de": "scallion",  # 다진 쪽파 → 쪽파
    "fs_32a3ea829f": "fs_4e3319d7ac",  # 다진 실파 → 실파
    "fs_acbd18d3eb": "zucchini",  # 다진 애호박 → 애호박
    "fs_047aba7588": "tofu",  # 으깬 두부 → 두부
    "fs_bc26a27590": "tofu",  # 으깬두부 → 두부
    "fs_54bbbac76d": "tofu",  # 단단한 두부 → 두부
    "fs_d6b78a8b44": "tofu",  # 부침두부 → 두부
    "fs_c079d19d7c": "broccoli",  # 브로컬리 → 브로콜리
    "fs_db05c5f4cc": "broccoli",  # 다진 브로콜리 → 브로콜리
    "fs_16d0a2861e": "button_mushroom",  # 양송이 → 양송이버섯
    "fs_673beca5a7": "king_oyster_mushroom",  # 새송이 → 새송이버섯
    "fs_d350e3a6d5": "shiitake",  # 표고 → 표고버섯
    "fs_6eb8ecd0e0": "shiitake",  # 생 표고버섯 → 표고버섯
    "fs_2fab44fc00": "oyster_mushroom",  # 느타리 → 느타리버섯
    "fs_9151baf767": "celery",  # 샐러리 → 셀러리
    "fs_5f99118476": "celery",  # 샐러리다진것 → 셀러리
    "fs_751b295036": "fs_6a3a59f254",  # 다진 청피망 → 청피망
    "fs_c2733c9f94": "fs_f136fa4ff3",  # 다진 홍피망 → 홍피망
    "fs_c190277c69": "paprika",  # 다진 파프리카 → 파프리카
    "fs_649ac3a53d": "fs_7a83acced4",  # 통마늘 → 마늘
    "fs_311e1c5e1a": "fs_7a83acced4",  # 깐마늘 → 마늘
    "fs_461f49cd3b": "fs_7a83acced4",  # 알마늘 → 마늘
    "fs_189eb14b02": "fs_7a83acced4",  # 납작 썬 마늘 → 마늘
    "fs_679cd7b192": "fs_c24465c47c",  # 케첩 → 토마토케첩
    "fs_7af46212bc": "fs_7ba0bfa9a5",  # 녹말 → 전분
    "fs_db0766e604": "fs_7ba0bfa9a5",  # 녹말가루 → 전분
    "fs_6d517a7a8a": "fs_7ba0bfa9a5",  # 전분가루 → 전분
    "fs_00d0861e7c": "fs_e29435ae92",  # 올리브유 → 올리브오일
    "fs_99585df0fb": "fs_8ca534dba1",  # 멥쌀 → 쌀
    "fs_7e0d3138c5": "fs_8ca534dba1",  # 불린 쌀 → 쌀
    "fs_6a53250b77": "fs_8ca534dba1",  # 불린쌀 → 쌀
    "fs_9b4bb52cd7": "fs_1283cbaee7",  # 쌀밥 → 밥
    "fs_861ce58151": "fs_1283cbaee7",  # 찬밥 → 밥
    "fs_08d27760d1": "fs_73559c5bc0",  # 모차렐라치즈 → 모짜렐라치즈
    "fs_b4aff44b72": "fs_73559c5bc0",  # 모차렐라 치즈 → 모짜렐라치즈
    # #501 R2: a fridge photo reads the plain name.
    "fs_3af544df5c": "hr_7ce6ef68d5",  # 돼지갈비 → 갈비 (both 돼지고기)
    "fs_1cceba0f0f": "fs_6fe7c1bf61",  # 청고추 → 풋고추
    "fs_e5c05adf80": "fs_8f6841cb52",  # 생강즙 → 생강
    "fs_72af904e38": "fs_8f6841cb52",  # 다진생강 → 생강
    "fs_f56b7e1815": "fs_8f6841cb52",  # 다진 생강 → 생강
    "fs_ed1970e738": "fs_61569786db",  # 배즙 → 배
}


# A cut the parent registered stands for the plain ingredient a recipe asks for, one way
# only: 돼지고기 앞다리살 in the fridge means 돼지고기 is there, not the reverse.
PART_OF = {
    "pork_shoulder": "fs_68e53dd432",  # 돼지고기 앞다리살 → 돼지고기
    "mackerel": "fs_95aff2e2e2",  # 고등어 순살 → 고등어
    "chicken_thigh": "fs_26cfa6b52c",  # 닭다리살 → 닭고기
    "beef_brisket": "fs_bb59b3a988",  # 소고기 양지 → 소고기
    "beef_sirloin": "fs_bb59b3a988",  # 소고기 등심 → 소고기
}


@lru_cache(maxsize=1)
def _spacing_alias() -> dict[str, str]:
    """IDs whose names differ only by spaces (닭 가슴살·닭가슴살, 83 pairs) are one food.
    The seed ID wins, else the smallest ID."""
    groups: dict[str, list[str]] = {}
    for path in (DATA_DIR / "ingredients.json", IMPORTED[1], IMPORTED_HOME[1]):
        if path.exists():
            for row in json.loads(path.read_text("utf-8")):
                key = "".join(row["name"].split())
                groups.setdefault(key, []).append(row["ingredient_id"])
    alias = {}
    for ids in groups.values():
        if len(set(ids)) > 1:
            keep = next((i for i in ids if not i.startswith(("fs_", "hr_"))), min(ids))
            alias.update({i: keep for i in ids if i != keep})
    return alias


def same_food(ingredient_id: str) -> str:
    first = SAME_FOOD.get(ingredient_id, ingredient_id)
    first = _spacing_alias().get(first, first)
    return SAME_FOOD.get(first, first)


# Appliance codes accepted from conditions, mapped to the names in the seed.
APPLIANCES: dict[str, str] = {
    "stove": "가스레인지_인덕션",
    "oven": "오븐",
    "air_fryer": "에어프라이어",
    "microwave": "전자레인지",
    "rice_cooker": "전기밥솥",
}

CHECKLIST = ("split_point_works", "amounts_ok", "time_ok", "challenge_awareness_ok")
REVIEWER_IDS = frozenset({"R1", "R2", "R3", "R4", "R5", "R6"})
# Team data review (#125 PM decision, policy #239), kept apart from cooking evidence.
# shortcut: field names are the R3 draft; rename once the R2·R3·R6 contract settles them.
DATA_REVIEW_CHECKLIST = (
    "source_terms_ok",  # 출처·이용 조건
    "ingredients_mapped",  # 원본/변환 재료·양념 원재료 매핑
    "allergens_mapped",  # 알레르기 코드
    "steps_amounts_ok",  # 조리 단계·단위·분량 근거
    "challenge_awareness_ok",  # 도전 채소 실제 포함·아이에게 알리는 방법
)
CROSS_CHECKER_IDS = frozenset({"R2", "R5"})
# AI review (#254 option 1): two independent passes in opposite directions, then the
# code invariants. Models are recorded as models, never as a person's review.
AI_REVIEW_METHOD = "ai_dual_review"
AI_REVIEW_DIRECTIONS = frozenset({"source_to_converted", "converted_to_source"})
# Food group of each master ingredient (5군 used by planning, plus 양념 for seasonings,
# stock and water that count toward no group). Every ingredient must carry one.
# 미확인: added from a recipe source and not classified yet; no score counts it.
INGREDIENT_FOOD_GROUPS = frozenset({"곡류", "단백질", "채소", "과일", "유제품", "양념", "미확인"})


class CatalogError(ValueError):
    pass


def evidence_problems(combo: dict[str, Any], today: dt.date | None = None) -> list[str]:
    """Why a combination may not be ``verified`` (empty = evidence complete)."""
    v = combo.get("verification") or {}
    problems = []
    if v.get("cooked") is not True:
        problems.append("cooked")
    reviewers = v.get("cooked_by")
    if (
        not isinstance(reviewers, list)
        or not reviewers
        or any(
            not isinstance(reviewer, str) or reviewer not in REVIEWER_IDS for reviewer in reviewers
        )
    ):
        problems.append("cooked_by")
    try:
        cooked_on = dt.date.fromisoformat(v.get("cooked_on"))
        if cooked_on > (today or dt.date.today()):
            problems.append("cooked_on_future")
    except (TypeError, ValueError):
        problems.append("cooked_on")
    photos = v.get("photo_keys")
    if (
        not isinstance(photos, list)
        or not photos
        or not all(isinstance(k, str) and k.strip() for k in photos)
    ):
        problems.append("photo_keys")
    checklist = v.get("checklist") or {}
    # A menu eaten together from start to end (split: null) has no split point to check.
    required = CHECKLIST if combo.get("split") is not None else CHECKLIST[1:]
    if not isinstance(checklist, dict) or not all(checklist.get(k) is True for k in required):
        problems.append("checklist")
    if (combo.get("time") or {}).get("measured") is not True:
        problems.append("time_measured")
    return problems


def data_review_problems(combo: dict[str, Any], today: dt.date | None = None) -> list[str]:
    """Why this menu version has no team data review (empty = review complete).

    Independent of ``status`` and cooking evidence: it does not make a menu
    offerable by itself. Each version needs its own record.
    """
    review = combo.get("data_review")
    if not isinstance(review, dict):
        return ["missing"]
    required = DATA_REVIEW_CHECKLIST
    # Shared options (#375) are a separate visible piece from one team template, not
    # part of the recipe the review read, so they do not need its awareness item.
    menu_options = [
        o for o in combo["challenge_slot"]["options"] if o.get("source") != SHARED_CHALLENGE_SOURCE
    ]
    if not menu_options:
        required = tuple(k for k in required if k != "challenge_awareness_ok")

    def complete(checklist):
        return isinstance(checklist, dict) and all(checklist.get(k) is True for k in required)

    problems = []
    if review.get("method") == AI_REVIEW_METHOD:
        # A model is not a reviewer ID: person fields on an AI record would read as human review.
        if "reviewed_by" in review or "cross_checked_by" in review:
            problems.append("human_fields")
        if review.get("requested_by") not in REVIEWER_IDS:
            problems.append("requested_by")
        passes = review.get("passes")
        if (
            not isinstance(passes, list)
            or len(passes) != 2
            or not all(isinstance(p, dict) for p in passes)
            or {p.get("direction") for p in passes} != AI_REVIEW_DIRECTIONS
            or not all(isinstance(p.get("model"), str) and p["model"].strip() for p in passes)
            or any(p["model"].strip() in REVIEWER_IDS for p in passes)
        ):
            problems.append("passes")
        elif not all(complete(p.get("checklist")) for p in passes):
            problems.append("checklist")
        if review.get("invariants_ok") is not True:
            problems.append("invariants_ok")
    elif "method" in review:
        return ["method"]
    else:
        author = review.get("reviewed_by")
        if not isinstance(author, str) or author not in REVIEWER_IDS:
            problems.append("reviewed_by")
        checker = review.get("cross_checked_by")
        if not isinstance(checker, str) or checker not in CROSS_CHECKER_IDS or checker == author:
            problems.append("cross_checked_by")
        if not complete(review.get("checklist")):
            problems.append("checklist")
    try:
        if dt.date.fromisoformat(review.get("reviewed_on")) > (today or dt.date.today()):
            problems.append("reviewed_on_future")
    except (TypeError, ValueError):
        problems.append("reviewed_on")
    return problems


def is_data_reviewed(combo: dict[str, Any]) -> bool:
    return not data_review_problems(combo)


@dataclass(frozen=True)
class Catalog:
    combos: tuple[dict[str, Any], ...]
    ingredients: dict[str, dict[str, Any]]

    def get(self, combo_id: Any, version: Any) -> dict[str, Any] | None:
        for combo in self.combos:
            if combo["combo_id"] == combo_id and combo["version"] == version:
                return copy.deepcopy(combo)
        return None

    def latest_version(self, combo_id: Any) -> int | None:
        versions = [c["version"] for c in self.combos if c["combo_id"] == combo_id]
        return max(versions) if versions else None

    def published(
        self, statuses: Iterable[str], *, include_duplicates: bool = False
    ) -> list[dict[str, Any]]:
        """Latest versions in ``statuses``. A second copy of the same recipe and a recipe
        that cannot be cooked as written are left out (``display_fixes``);
        ``get`` still finds them for saved plans and waiting jobs."""
        allowed = set(statuses)
        hidden = () if include_duplicates else display_fixes.HIDDEN
        latest: dict[str, dict[str, Any]] = {}
        for combo in self.combos:
            current = latest.get(combo["combo_id"])
            if current is None or combo["version"] > current["version"]:
                latest[combo["combo_id"]] = combo
        return [
            copy.deepcopy(c)
            for combo_id, c in sorted(latest.items())
            if c["status"] in allowed and combo_id not in hidden
        ]

    def ingredient_allergens(self, ingredient_id: str) -> frozenset[str]:
        item = self.ingredients.get(ingredient_id)
        return allergens.normalize_all(item["allergens"]) if item else frozenset()

    def label_check_allergens(self, ingredient_id: str) -> list[str]:
        """Allergens some products of this ingredient contain (#257): shown at the label
        check, never used to filter, since the parent's label decides."""
        item = self.ingredients.get(ingredient_id) or {}
        codes = allergens.normalize_all(item.get("label_check_allergens", []))
        return sorted(allergens.ALLERGENS[code] for code in codes)

    def label_look_for(self, ingredient_id: str, avoid: Iterable[str]) -> list[str]:
        """What the parent looks for on this label: known variations, plus the family's own
        allergies when the product is a mix (``MIXED_PRODUCT``). Never used to filter (#257)."""
        names = self.label_check_allergens(ingredient_id)
        item = self.ingredients.get(ingredient_id)
        if item is None or MIXED_PRODUCT.search(item["name"]):
            names += sorted(allergens.ALLERGENS[code] for code in avoid)
        return list(dict.fromkeys(names))

    def food_group(self, ingredient_id: str) -> str | None:
        item = self.ingredients.get(ingredient_id)
        return item["food_group"] if item else None

    def is_processed(self, ingredient_id: str) -> bool:
        item = self.ingredients.get(ingredient_id)
        # Unknown ingredient: treat as processed so its label must be confirmed.
        return True if item is None else bool(item["processed"])

    @cached_property
    def _exclusion_groups(self) -> dict[str, set[str]]:
        groups: dict[str, set[str]] = {}
        for iid, item in self.ingredients.items():
            groups.setdefault(display_fixes.exclusion_name(item["name"]), set()).add(iid)
        return groups

    def exclusion_ids(self, value: str) -> frozenset[str]:
        """Resolve saved IDs, original names and corrected display names together."""
        name = self.ingredients[value]["name"] if value in self.ingredients else value
        return frozenset(self._exclusion_groups.get(display_fixes.exclusion_name(name), ()))

    def family_exclusion_ids(self, value: str) -> frozenset[str]:
        """Block compound ingredients too, without treating them as the same stock ID."""
        exact = self.exclusion_ids(value)
        if not exact:
            # Unknown input must still cause exclusion_unresolved, never a fuzzy match.
            return exact
        name = self.ingredients[value]["name"] if value in self.ingredients else value
        key = "".join(display_fixes.exclusion_name(name).split())
        whole = _WHOLE_NAMES.get(key)
        terms = (key, *_FAMILY_TERMS.get(key, ()))

        def matches(text: str) -> bool:
            compact = "".join(text.split())
            if whole is not None:
                return compact in whole
            return any(term in compact for term in terms)

        return exact.union(
            iid
            for other, ids in self._exclusion_groups.items()
            for iid in ids
            if matches(other) or matches(self.ingredients[iid]["name"])
        )

    def id_for_name(self, name: Any) -> str | None:
        if not isinstance(name, str) or not name:
            return None
        if name in self.ingredients:
            return name
        for ingredient_id, item in self.ingredients.items():
            if item["name"] == name:
                return ingredient_id
        return None


def check(catalog: Catalog) -> None:
    keys = Counter((c["combo_id"], c["version"]) for c in catalog.combos)
    duplicates = sorted(key for key, count in keys.items() if count > 1)
    if duplicates:
        raise CatalogError(f"duplicate combination versions: {duplicates}")
    for iid, item in catalog.ingredients.items():
        # Caught at load, not when a label-check row is built (#277 review).
        names = item.get("label_check_allergens", [])
        try:
            if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                raise ValueError(names)
            allergens.normalize_all(names)
        except ValueError as exc:
            raise CatalogError(f"{iid}: label_check_allergens {names!r}") from exc
    for combo in catalog.combos:
        if combo["status"] == "verified" and (problems := evidence_problems(combo)):
            raise CatalogError(
                f"{combo['combo_id']} v{combo['version']} verified without {problems}"
            )
        # Absent means not reviewed yet; a record that is present must be complete.
        if "data_review" in combo and (problems := data_review_problems(combo)):
            raise CatalogError(
                f"{combo['combo_id']} v{combo['version']} data_review incomplete: {problems}"
            )
        for ing in combo["ingredients"]:
            if ing["ingredient_id"] not in catalog.ingredients:
                raise CatalogError(
                    f"{combo['combo_id']}: unknown ingredient {ing['ingredient_id']}"
                )
            for scope in ("adult", "child", "fixed"):
                amount = ing["amount"].get(scope)
                if amount is not None and amount["min"] > amount["max"]:
                    raise CatalogError(
                        f"{combo['combo_id']} {ing['ingredient_id']}: {scope} min exceeds max"
                    )
        if combo.get("split") is None:
            finishes = combo.get("finishes") or {}
            tip = combo.get("child_tip")
            if (
                finishes.get("adult")
                or finishes.get("child")
                or not (isinstance(tip, str) and tip.strip())
            ):
                raise CatalogError(
                    f"{combo['combo_id']}: no split needs empty finishes and a child_tip"
                )
        # Each challenge option must be backed by exactly one challenge ingredient row,
        # so allergy/exclusion checks always see the vegetable that is served.
        rows = [i["name"] for i in combo["ingredients"] if i["role"] == "challenge"]
        options = [o["vegetable"] for o in combo["challenge_slot"]["options"]]
        if sorted(rows) != sorted(options) or len(set(rows)) != len(rows):
            raise CatalogError(
                f"{combo['combo_id']}: challenge options {options} != challenge rows {rows}"
            )


# Menus and ingredients converted from 식품안전나라 recipes (importers/foodsafety_catalog.py).
# Opt-in: they are not team data reviewed (#239), and the C001 demo mounts its own
# combos.json, so service and demo consumers keep reading the seed only (#249 review).
IMPORTED = (DATA_DIR / "foodsafety_combos.json", DATA_DIR / "foodsafety_ingredients.json")
# Basic home dishes (김치찌개, 미역국) converted from the 농정원 recipe Open API (#417), same rules.
IMPORTED_HOME = (DATA_DIR / "mafra_combos.json", DATA_DIR / "mafra_ingredients.json")
# AI data review records (#254), kept apart so a re-import never erases them. A record
# applies only to the exact content it reviewed (same rule as a label hash).
AI_REVIEWS = DATA_DIR / "reviews" / "ai_review.json"


def content_hash(combo: dict[str, Any]) -> str:
    """sha256 of a menu version as converted, without its review."""
    body = {k: v for k, v in combo.items() if k != "data_review"}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def attach_reviews(combos: list[dict[str, Any]], records: list[dict[str, Any]]) -> None:
    """Give each reviewed menu its record and the recipe servings the review estimated.

    A record whose hash no longer matches the menu is ignored: changed content needs a
    new review. The estimated servings replace the importer's 2+1 guess.
    """
    by_key = {(r["combo_id"], r["version"]): r for r in records}
    for combo in combos:
        record = by_key.get((combo["combo_id"], combo["version"]))
        if record is None or record["content_sha256"] != content_hash(combo):
            continue
        combo["data_review"] = record["data_review"]
        servings = record["recipe_servings"]
        combo["recipe_servings"] = servings
        # "source" (the recipe states it) or "ai_estimate" (both passes estimated it).
        combo["recipe_servings_source"] = record["servings_source"]
        combo["servings_basis"] = {"adults": servings, "children": 0}


def _apply_recipe_amounts(combos: list[dict[str, Any]]) -> None:
    # Keep imported source rows intact for the importer and the review hashes.
    data = json.loads((DATA_DIR / "recipe_amounts.json").read_text("utf-8"))
    amounts = data["amounts"]
    for combo in combos:
        servings = sum(combo["servings_basis"].values())
        for index, row in enumerate(combo["ingredients"]):
            patch = amounts.get(combo["combo_id"], {}).get(str(index))
            if (
                patch
                and row["amount"]["unit"] == "적당량"
                and row["name"] == display_fixes._fix_typos(patch["name"])
                and servings == patch["servings"]
            ):
                row.update(
                    amount=copy.deepcopy(patch["amount"]), amount_basis=patch["amount_basis"]
                )
        # Blanching water the steps already name is not an ingredient to measure.
        drops = set(data["drops"].get(combo["combo_id"], ()))
        if drops:
            combo["ingredients"] = [
                row
                for index, row in enumerate(combo["ingredients"])
                if index not in drops or row["amount"]["unit"] != "적당량"
            ]


def _ro(word: str) -> str:
    """로/으로 after ``word`` (ㄹ batchim and no batchim take 로)."""
    code = ord(word[-1]) - 0xAC00
    return "로" if not 0 <= code < 11172 or code % 28 in (0, 8) else "으로"


def _eul(word: str) -> str:
    code = ord(word[-1]) - 0xAC00
    return "를" if not 0 <= code < 11172 or code % 28 == 0 else "을"


def _mentioned(name: str, text: str) -> bool:
    flat = name.replace(" ", "")
    keys = {flat, flat[:2]}
    if "후추" in flat or "후춧" in flat:
        keys.update(("후추", "후춧"))
    if "깨" in flat:
        keys.add("깨")
    if flat.endswith(("기름", "식용유", "오일")) and flat not in ("참기름", "들기름", "고추기름"):
        keys.add("기름")
    return any(key in text for key in keys)


_PEPPER = "{names}{eul} 조금 뿌린다."
_POLITE = (
    ("간한다.", "간해요."),
    ("넣는다.", "넣어요."),
    ("맞춘다.", "맞춰요."),
    ("마무리한다.", "마무리해요."),
    ("한다.", "해요."),
    ("쓴다.", "써요."),
    ("뿌린다.", "뿌려요."),
)


_PEP = (
    r"(?<![가-힣])(?:흰\s?|백|굵은\s?|검은\s?)?(?:통후추|후춧가루|후추가루|후추)"
    r"(?:\s*\([^)]*\))?(?:\s*(?:약간|조금|살짝))?"
)
_LINK = r"(?:\s*[,·]\s*|(?<=[가-힣)])(?:와|과|및|이나|나|또는)\s+|\s+(?:및|또는)\s+)"
_PEP_AFTER = re.compile(
    r"(\S+?)" + _LINK + _PEP + r"(으로|로|을|를|과|와|이나|나)?(?=[\s,.)만도에]|$)"
)
_PEP_BEFORE = re.compile(_PEP + r"(?:\s*[,·]\s*|(?:와|과|및|이나|나)\s+)")
_PEP_ALONE = re.compile(_PEP)


def _after(word: str, particle: str | None) -> str:
    """Re-attach the particle the removed pepper carried to the word before it."""
    if not particle:
        return word
    bare = re.sub(r"\([^)]*\)$", "", word)  # 소금(5g) takes 소금's particle
    code = ord(bare[-1]) - 0xAC00 if bare else -1
    batchim = 0 <= code < 11172 and code % 28 != 0
    pick = {
        "로": "으로" if batchim and code % 28 != 8 else "로",
        "을": "을" if batchim else "를",
        "와": "과" if batchim else "와",
        "나": "이나" if batchim else "나",
    }
    base = {
        "으로": "로",
        "로": "로",
        "을": "을",
        "를": "을",
        "과": "와",
        "와": "와",
        "이나": "나",
        "나": "나",
    }
    return word + pick[base[particle]]


def _no_pepper(text: str, shared: bool) -> tuple[str, bool]:
    """Pepper out of a step the child eats. Returns the text and whether pepper was taken out
    (so the adult share gets it back at the end) rather than kept as "어른 몫만"."""
    if not _PEP_ALONE.search(text) or "어른 몫" in text:
        return text, False
    new = _PEP_AFTER.sub(lambda m: _after(m.group(1), m.group(2)), text)
    new = _PEP_BEFORE.sub("", new)
    # "후춧가루를 넣고 끓인다" loses the clause; "후춧가루를 뿌려 밑간한다" keeps it (below).
    new = re.sub(
        _PEP + r"(?:을|를)\s*(?:넣고|넣어|뿌리고|뿌려)\s+(?!밑간|간|마리네이드|재)(?=\S)", "", new
    )
    if not _PEP_ALONE.search(new):
        return new, True
    if shared:  # pepper alone on food both shares eat: only the adult share gets it
        return _PEP_ALONE.sub(lambda m: "어른 몫만 " + m.group(0), new, count=1), False
    sentences = [x for x in re.split(r"(?<=[.])\s+", new) if not _PEP_ALONE.search(x)]
    return " ".join(sentences) or re.sub(_PEP + r"\S*\s*", "", new), True


def _liquid_ml(text: str) -> str:
    """#517: "올리브유(10g)", "물 50g" in a step read in ml, like the ingredient list."""
    from app.planning.measures import LIQUID_ENDINGS, WATER

    names = "|".join(sorted({*LIQUID_ENDINGS, *WATER, "국물"}, key=len, reverse=True))
    # "국물 50g을" too, with the particle that follows 밀리리터 instead of 그램.
    swap = {"을": "를", "이": "가", "과": "와", "은": "는", "으로": "로"}
    unit = r"\s*g(으로|[을이과은](?![가-힣])|(?=$|[^A-Za-z가-힣]|[에의도만]))"
    return re.sub(
        rf"((?:{names})\s*\(?\s*\d+(?:\.\d+)?){unit}",
        lambda m: m[1] + "ml" + swap.get(m[2], m[2]),
        text,
    )


def _liquids_in_ml(combos: list[dict[str, Any]]) -> None:
    for combo in combos:
        guide = (combo.get("guide") or {}).get("steps", {})
        plain = [*combo["common_steps"], *(s for v in combo["finishes"].values() for s in v)]
        for step in [*plain, *(g for rows in guide.values() for g in rows)]:
            new = _liquid_ml(step["text"])
            if new != step["text"]:
                if any(step is x for x in plain):
                    step.setdefault("source_text", step["text"])
                step["text"] = new


def _keep_pepper_adult(combos: list[dict[str, Any]]) -> None:
    """#517: no pepper in the 아이 몫 — neither its own steps nor the steps both shares eat."""
    for combo in combos:
        if "child" not in combo["finishes"]:
            continue
        pepper = next(
            (r["name"] for r in combo["ingredients"] if re.search("후추|후춧", r["name"])), None
        )
        guide = (combo.get("guide") or {}).get("steps", {})
        adult = combo["finishes"].get("adult") or []
        # The plain steps and the beginner guide are fixed apart, so the menu is the same
        # with or without a guide; each gets the adult pepper note only if it lost pepper.
        for view, scopes in (("plain", None), ("guide", guide)):
            moved = False
            for scope in ("common", "child"):
                if view == "plain":
                    rows = (
                        combo["common_steps"] if scope == "common" else combo["finishes"]["child"]
                    )
                else:
                    rows = scopes.get(scope, [])
                for step in rows:
                    new, took = _no_pepper(step["text"], scope == "common")
                    if new != step["text"]:
                        if view == "plain":
                            step.setdefault("source_text", step["text"])
                        step["text"] = new
                        moved |= took and scope == "common"
            if view == "plain":
                pool = adult or combo["common_steps"]
                every = [combo["common_steps"], *combo["finishes"].values()]
            else:
                pool = guide.get("adult" if adult else "common", [])
                every = list(guide.values())
            # A listed pepper no step mentions at all still needs telling how it is used.
            unsaid = not any(_PEP_ALONE.search(s["text"]) for rows in every for s in rows)
            if not ((moved or unsaid) and pepper and pool):
                continue
            target = pool[-1]
            said = "".join(s["text"] for s in [*pool[:-1], target]) if adult else target["text"]
            if view == "guide":
                said += "".join(
                    g["text"] for rows in guide.values() for g in rows if "어른 몫" in g["text"]
                )
            if _PEP_ALONE.search(said):
                continue
            note = (
                " "
                + ("" if adult else "어른 몫에는 ")
                + _PEPPER.format(names=pepper, eul=_eul(pepper)).replace(
                    "통후추를 조금", "통후추를 갈아 조금"
                )
            )
            # Same voice as the step it joins (some plain steps are already 해요체), and a
            # step the source left without a full stop gets one first.
            text = target["text"].rstrip()
            if view == "guide" or text.endswith(("요.", "요")):
                note = note.replace("뿌린다.", "뿌려요.")
            text += "" if text.endswith((".", "!", "?")) else "."
            if view == "plain":
                target.setdefault("source_text", target["text"])
            target["text"] = text + note


def _drop_to_taste_words(combos: list[dict[str, Any]]) -> None:
    """#517: the steps never say 적당량; they name the amount the ingredient list holds."""
    for combo in combos:
        water = next(
            (
                r["amount"]["fixed"]["min"]
                for r in combo["ingredients"]
                if r["name"] == "물"
                and r["amount"].get("unit") in ("ml", "g")
                and r["amount"].get("fixed")
            ),
            None,
        )
        guide = [g for rows in (combo.get("guide") or {}).get("steps", {}).values() for g in rows]
        steps = [*combo["common_steps"], *(s for v in combo["finishes"].values() for s in v)]
        for step in [*steps, *guide]:
            if "적당량" not in step["text"]:
                continue
            new = re.sub(r"적당량\((\d+\s*g)\)", r"\1", step["text"])
            if water is not None:  # fixed water is per batch, so the number holds at any headcount
                new = new.replace("물을 적당량", f"물 {water:g}ml를")
                new = new.replace("적당량의 물을", f"물 {water:g}ml를")
            if any(step is s for s in steps):
                step.setdefault("source_text", step["text"])
            step["text"] = new


_SAY_DIGIT = "영일이삼사오육칠팔구"


def _eun(word: str) -> str:
    last = _SAY_DIGIT[int(word[-1])] if word[-1].isdigit() else word[-1]
    code = ord(last) - 0xAC00
    return "는" if not 0 <= code < 11172 or code % 28 == 0 else "은"


_MAIN_GROUPS = frozenset(
    {"주재료", "필수 재료", "필수재료", "추가 재료", "재료", "가정 간편식 재료", "간편식 재료"}
    | {"곁들임채소", "곁들이채소", "곁들임", "장식", "고명"}
)


def _group_label(group: str | None) -> str | None:
    """The importer's group as a step would name it: "... [소스소개] 밑간양념" → 밑간양념."""
    if not group:
        return None
    if "소스소개" in group:
        group = re.split(r"소스소개\s*\]?", group)[-1]
    group = group.strip(" []")
    if not group or group in _MAIN_GROUPS or re.search(r"\d\s*g", group):
        return None
    return group if _mixed(group) else None


def _mixed(label: str) -> bool:
    """A label for something mixed in a step (소스, 밑간), not a dish part (주먹밥) or 다진."""
    return bool(re.search(r"소스|양념|밑간|드레싱|장|물|육수|국물|반죽|소$|무침|초|즙", label))


def _said(name: str, text: str) -> bool:
    return _mentioned(name, text) or _mentioned(name.split()[-1], text)


def _source_groups(combo: dict[str, Any], draft: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """[("고기 밑간", ["설탕", "저염간장", ...]), ...] from the 식품안전나라 lines: a label
    ("고기 밑간 설탕(1.5g)", "- 양념 : 간장 10g", or the importer's group) opens a group."""
    names = {r["name"].replace(" ", ""): r["name"] for r in combo["ingredients"]}
    groups: list[tuple[str, list[str]]] = []
    last_group = None
    for item in draft["ingredients"]:
        parts = re.split(r"\s+-\s*([^:]+?)\s*:\s*", item["raw"])
        if item["group"] != last_group:
            last_group = item["group"]
            if label := _group_label(item["group"]):
                groups.append((label, []))
            elif groups:
                groups.append(("재료", []))
        for k, part in enumerate(parts):
            if k % 2:  # a "- 양념 :" label
                groups.append((part.strip() if _mixed(part) else "재료", []))
                continue
            # "간장 10g" → 간장; "소스1 발사믹식초(5g)" keeps its label's number.
            words = re.split(r"\(|(?<![가-힣])\d|\s\d", part)[0].split()
            for cut in range(min(3, len(words) - 1), -1, -1):
                rest = "".join(words[cut:])
                if rest in names:
                    if cut and not _mixed(" ".join(words[:cut])):
                        continue
                    if cut:
                        groups.append((" ".join(words[:cut]), []))
                    if groups and names[rest] not in groups[-1][1]:
                        groups[-1][1].append(names[rest])
                    break
    return [(label, rows) for label, rows in groups if label != "재료" and rows]


def _label_at(label: str, text: str) -> re.Match[str] | None:
    """The label in a step, spaces optional ("고기밑간" = "고기 밑간"), not already followed by
    its list."""
    chars = r"\s*".join(map(re.escape, label.replace(" ", "")))
    # Followed by a particle or a break, so 양념 is not caught inside 양념장 or 양념하고.
    # Not the tail of a longer word either: the 소스 group is not 간장소스 (F0489).
    return re.search(
        r"(?<![가-힣])" + chars + r"(?=[\s,.)을를이가은는에과와로으의도만]|$)(?!\s*\()", text
    )


def _spoonable(name: str) -> bool:
    from app.planning.measures import _spoonable as spoonable

    return spoonable(name)


def _spell_out_groups(combos: list[dict[str, Any]]) -> None:
    """#517: "고기 밑간에 재운다", "3가지 소스를 만든다" say what goes in, from the source's own
    ingredient groups (the importer kept the names but dropped the group labels)."""
    path = DATA_DIR / "imports" / "foodsafety_drafts.json"
    drafts = {f"F{int(d['source']['rcp_seq']):04d}": d for d in json.loads(path.read_text("utf-8"))}
    for combo in combos:
        draft = drafts.get(combo["combo_id"]) or {"ingredients": []}
        guide = (combo.get("guide") or {}).get("steps", {})
        plain = [*combo["common_steps"], *(s for v in combo["finishes"].values() for s in v)]
        guided = [g for rows in guide.values() for g in rows]
        for rows, polite in ((plain, False), (guided, True)):
            unsaid: list[tuple[str, list[str]]] = []
            for label, names in _source_groups(combo, draft) if draft["ingredients"] else []:
                listed = "(" + ", ".join(names) + ")"
                step = next((x for x in rows if _label_at(label, x["text"])), None)
                if step is None:
                    unsaid.append((label, names))
                    continue
                if all(_said(n, step["text"]) for n in names):
                    continue
                # "녹말가루를 제외한 소스": the list leaves out what the step holds back.
                kept = [
                    n
                    for n in names
                    if not re.search(re.escape(n) + r"[을를]?\s*(?:제외|뺀|빼고)", step["text"])
                ]
                listed = "(" + ", ".join(kept) + ")"
                at = _label_at(label, step["text"])
                if not polite:
                    step.setdefault("source_text", step["text"])
                step["text"] = step["text"][: at.end()] + listed + step["text"][at.end() :]
            # No group in the source: seasonings no step names go to the step that says
            # "양념장을 끓인다" (the only place they can be used).
            said = " ".join(x["text"] for x in rows)

            loose = [
                r["name"]
                for r in combo["ingredients"]
                if r.get("role") != "challenge"
                and (_spoonable(r["name"]) or r["name"].startswith("다진"))
                and not r["name"].endswith("식용유")
                and not re.search("고추|고춧", r["name"])  # never guessed into a shared step
                and not _said(r["name"], said)
            ]
            sauce_word = (
                r"(양념장|초간장|소스|드레싱|양념)"
                r"(?=[\s,.)을를이가은는에과와로으의도만]|$)(?!\s*\()"
            )
            bought = {r["name"].replace(" ", "") for r in combo["ingredients"]}
            sauce, at = None, None
            for x in rows:  # a sauce the step makes, not a bought 굴소스
                for m in re.finditer(r"[가-힣]*" + sauce_word, x["text"]):
                    if m.group(0).replace(" ", "") not in bought and re.search(
                        r"만든|만들|섞|끓|졸|볶|양념하|재우|재워", x["text"]
                    ):
                        sauce, at = x, m
                        break
                if sauce:
                    break
            loose = list(dict.fromkeys(loose))
            if len(loose) >= 3 and sauce and not unsaid:
                if not polite:
                    sauce.setdefault("source_text", sauce["text"])
                sauce["text"] = (
                    sauce["text"][: at.end()]
                    + "("
                    + ", ".join(loose)
                    + ")"
                    + sauce["text"][at.end() :]
                )
            # 소스1·소스2 the steps call "3가지 소스": one sentence on the step naming 소스.
            numbered = [(label, n) for label, n in unsaid if label[-1].isdigit()]
            for base in {re.sub(r"\s*\d+$", "", label) for label, _ in numbered}:
                same = [
                    (label, n) for label, n in numbered if re.sub(r"\s*\d+$", "", label) == base
                ]
                step = next(
                    (x for x in rows if base.replace(" ", "") in x["text"].replace(" ", "")), None
                )
                if step is None:
                    continue
                parts = [f"{label}{_eun(label)} {', '.join(n)}" for label, n in same]
                last = same[-1][1][-1]
                verb = "섞어 만들어요." if polite else "섞어 만든다."
                if not polite:
                    step.setdefault("source_text", step["text"])
                step["text"] += " " + ", ".join(parts) + _eul(last) + " " + verb


def _explain_unmeasured(combos: list[dict[str, Any]]) -> None:
    """#517: a row shown by name only must still be told in the steps how it is used."""
    for combo in combos:
        scoped = [("common", s) for s in combo["common_steps"]] + [
            (scope, s) for scope, rows in combo["finishes"].items() for s in rows
        ]
        text = "".join(step["text"] for _, step in scoped).replace(" ", "")
        missing = list(
            dict.fromkeys(
                row["name"]
                for row in combo["ingredients"]
                if row["amount"].get("unit") == "적당량" and not _mentioned(row["name"], text)
            )
        )
        if not missing:
            continue
        guide = {
            (scope, g["no"]): g
            for scope, rows in (combo.get("guide") or {}).get("steps", {}).items()
            for g in rows
        }

        guide_text = "".join(g["text"] for g in guide.values()).replace(" ", "")

        def add(scope: str, step: dict[str, Any], names: list[str], template: str) -> None:
            if scope == "child":  # 아이 몫 gets no pepper note
                names = [n for n in names if "후추" not in n and "후춧" not in n]
            if not names:
                return
            sentence = " " + template.format(
                names="·".join(names), ro=_ro(names[-1]), eul=_eul(names[-1])
            ).replace("통후추를 조금", "통후추를 갈아 조금")  # whole peppercorns (Codex rv5)
            step.setdefault("source_text", step["text"])
            step["text"] += sentence
            # The beginner guide often spells out "분량의 양념" already: say only the rest.
            unsaid = [n for n in names if not _mentioned(n, guide_text)]
            if (scope, step["no"]) in guide and unsaid:  # the beginner guide speaks in 해요체
                polite = " " + template.format(
                    names="·".join(unsaid), ro=_ro(unsaid[-1]), eul=_eul(unsaid[-1])
                ).replace("통후추를 조금", "통후추를 갈아 조금")
                for plain, soft in _POLITE:
                    polite = polite.replace(plain, soft)
                guide[(scope, step["no"])]["text"] += polite

        oils = [
            n
            for n in missing
            if n.replace(" ", "").endswith(("기름", "식용유", "오일"))
            and n.replace(" ", "") != "참기름"
        ]
        if oils:
            scope, step = next(
                (
                    (c, s)
                    for c, s in scoped
                    if re.search("튀기|튀겨|튀긴|기름|굽|구워|볶|지지|부치", s["text"])
                ),
                scoped[0],
            )
            add(scope, step, oils, "기름은 {names}{eul} 쓴다.")
        finish = [n for n in missing if n not in oils]
        pepper = [n for n in finish if "후추" in n or "후춧" in n]
        salt = [n for n in finish if n not in pepper and not re.search("참기름|깨", n)]
        garnish = [n for n in finish if n not in pepper and n not in salt]
        adult_pepper = pepper if "child" in combo["finishes"] else []
        if adult_pepper:  # 아이 몫 gets no pepper: only the adult finish says it, last.
            finish = [n for n in finish if n not in pepper]
            pepper = []
        done: set[tuple[int, str]] = set()

        def once(scope: str, step: dict[str, Any], names: list[str], template: str) -> None:
            if (id(step), template) not in done:
                done.add((id(step), template))
                add(scope, step, names, template)

        # Each 몫 reads the shared steps plus its own, so each gets its own note.
        tracks = [(scope, rows) for scope, rows in combo["finishes"].items() if rows] or [
            ("common", [])
        ]
        cooks = re.compile("볶|굽|구워|섞|버무|무치|무쳐|조려|조린|졸|찌|쪄|부쳐|지져|비벼|끓")
        for track, rows in tracks if finish else []:
            view = [("common", s) for s in combo["common_steps"]] + [(track, s) for s in rows]
            seasoned = next(
                ((c, s) for c, s in view if re.search(r"간하|간해|간을|간\s*맞", s["text"])), None
            )
            sauce = next(((c, s) for c, s in view if re.search("양념(?!된)", s["text"])), None)
            if sauce and not seasoned:
                once(*sauce, finish, "양념에는 {names}도 함께 넣는다.")
                continue
            left_salt, left_pepper = salt, pepper
            if seasoned:
                named = re.search(r"\S+(?:으로|로)\s*(?:간하|간을|간\s*맞)", seasoned[1]["text"])
                if salt:
                    once(
                        *seasoned,
                        salt,
                        "{names}{ro}도 간한다." if named else "간은 {names}{ro} 한다.",
                    )
                if pepper:
                    once(*seasoned, pepper, "{names}도 조금 넣는다.")
                left_salt = left_pepper = []
            last = view[-1]
            cooking = next(((c, s) for c, s in reversed(view) if cooks.search(s["text"])), last)
            if left_salt:
                baked = (
                    re.search("굽|구워|오븐|지져|부쳐", cooking[1]["text"])
                    and "끓" not in cooking[1]["text"]
                )
                once(
                    *cooking,
                    left_salt,
                    "굽기 전에 {names}{ro} 간한다." if baked else "{names}{ro} 간을 맞춘다.",
                )
            if left_pepper:
                once(*last, left_pepper, _PEPPER)
            if garnish:
                once(*last, garnish, "{names}{eul} 조금 뿌려 마무리한다.")
        if adult_pepper:
            adult = combo["finishes"].get("adult") or combo["common_steps"]
            add(
                "adult" if combo["finishes"].get("adult") else "common",
                adult[-1],
                adult_pepper,
                _PEPPER if combo["finishes"].get("adult") else "어른 몫에는 " + _PEPPER,
            )


def load_catalog(
    combos_path: Path | None = None,
    ingredients_path: Path | None = None,
    *,
    include_imported: bool = False,
) -> Catalog:
    """The seed catalog; ``include_imported`` adds the converted recipe menus."""
    combos = json.loads((combos_path or DATA_DIR / "combos.json").read_text("utf-8"))
    master = json.loads((ingredients_path or DATA_DIR / "ingredients.json").read_text("utf-8"))
    if include_imported and IMPORTED[0].exists():
        seed_count = len(combos)
        imported_master: list[dict[str, Any]] = []
        for combos_file, master_file in (IMPORTED, IMPORTED_HOME):
            combos += json.loads(combos_file.read_text("utf-8"))
            imported_master += json.loads(master_file.read_text("utf-8"))
        master += imported_master
        from app.planning import child_split, menu_class  # both import this module

        # Both review files hash the menu as converted, before any review is attached.
        base_hashes = {(c["combo_id"], c["version"]): content_hash(c) for c in combos}
        if AI_REVIEWS.exists():
            attach_reviews(combos, json.loads(AI_REVIEWS.read_text("utf-8")))
        if menu_class.MENU_CLASS.exists():
            records = json.loads(menu_class.MENU_CLASS.read_text("utf-8"))
            menu_class.attach_menu_classes(combos, records, base_hashes)
        from app.planning import child_notes

        # Before the splits, so a split version copies its base's confirmed note.
        child_notes.apply_child_notes(combos, child_notes.load_records(), base_hashes)
        if child_split.CHILD_SPLIT_REVIEWS.exists():
            records = json.loads(child_split.CHILD_SPLIT_REVIEWS.read_text("utf-8"))
            child_split.apply_child_splits(combos, records, base_hashes)
        # Last: the reviews above match on the stored text.
        display_fixes.apply(combos[seed_count:], imported_master, master)
        master = [i for i in master if i["ingredient_id"] not in display_fixes.SAME_INGREDIENTS]
    if combos_path is None:
        _apply_recipe_amounts(combos)
    from app.planning import recipe_guides  # imports this module

    # After display_fixes: a guide matches the step text as served.
    recipe_guides.apply_recipe_guides(combos)
    from app.planning import child_guides

    child_guides.apply_child_guides(combos, child_guides.load_records())
    if combos_path is None:
        # Last: guides match the step text before this note is added.
        _spell_out_groups(combos)
        _explain_unmeasured(combos)
        _drop_to_taste_words(combos)
        _keep_pepper_adult(combos)
        _liquids_in_ml(combos)
    ingredients = {}
    for item in master:
        ingredient_id = item["ingredient_id"]
        if ingredient_id in ingredients:
            raise CatalogError(f"duplicate ingredient ID: {ingredient_id}")
        if item.get("food_group") not in INGREDIENT_FOOD_GROUPS:
            raise CatalogError(f"{ingredient_id}: food_group must be one of the planning groups")
        ingredients[ingredient_id] = item
    catalog = Catalog(
        combos=tuple(combos),
        ingredients=ingredients,
    )
    check(catalog)
    return catalog


def dinner_reviewed_menus_enabled() -> bool:
    """Whether dinner recommendation also offers data-reviewed menus (default off)."""
    return os.environ.get(DINNER_REVIEWED_MENUS_ENV, "").strip().lower() == "on"


def load_dinner_catalog() -> Catalog:
    """The catalog dinner recommendation reads: converted recipes only when switched on.

    Switched on, converted main menus also get the shared challenge vegetable options
    (``challenge_defaults``) so a household with a challenge still gets candidates.
    """
    if not dinner_reviewed_menus_enabled():
        return load_catalog()
    from app.planning import challenge_defaults  # it imports this module

    catalog = load_catalog(include_imported=True)
    combos = challenge_defaults.attach(catalog, seed_menu_ids())
    catalog = Catalog(combos=tuple(combos), ingredients=catalog.ingredients)
    check(catalog)
    return catalog


def is_offerable(combo: dict[str, Any], *, reviewed: bool) -> bool:
    """One menu version's dinner eligibility, shared by ranking and every recheck (#375).

    ``reviewed`` off: ``verified`` only. On: ``verified`` plus main-course menus whose
    team data review is complete. Side dishes never become the dinner main. Whether
    the version is the latest one is checked by the caller.
    """
    if combo["status"] == "verified":
        return True
    return (
        reviewed
        and combo["status"] in ("candidate", "testing")
        and is_data_reviewed(combo)
        and (combo.get("menu_class") or {}).get("course") == "main"
    )


def offerable_menus(catalog: Catalog, *, reviewed: bool) -> list[dict[str, Any]]:
    """Latest menu versions dinner recommendation may offer (see ``is_offerable``)."""
    statuses = ("candidate", "testing", "verified") if reviewed else ("verified",)
    return [c for c in catalog.published(statuses) if is_offerable(c, reviewed=reviewed)]


@lru_cache(maxsize=1)
def seed_menu_ids() -> frozenset[str]:
    """Menu IDs of the team seed (``combos.json``); every other menu is a converted recipe."""
    combos = json.loads((DATA_DIR / "combos.json").read_text("utf-8"))
    return frozenset(c["combo_id"] for c in combos)
