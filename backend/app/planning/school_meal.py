"""Normalize confirmed school lunch for dinner overlap and food-group reporting."""

import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any
from unicodedata import normalize

from app.planning import allergens

# These numbers are the codes printed on the supplied lunch schedules.
LUNCH_ALLERGENS = dict(
    enumerate(
        (
            "egg",
            "milk",
            "buckwheat",
            "peanut",
            "soybean",
            "wheat",
            "mackerel",
            "crab",
            "shrimp",
            "pork",
            "peach",
            "tomato",
            "sulfites",
            "walnut",
            "chicken",
            "beef",
            "squid",
            "shellfish",
            "pine_nut",
        ),
        start=1,
    )
)

# Starter mappings from the supplied Songpa and Incheon schedules. Additional
# menu aliases must be curated and use the same categories as the dinner catalog.
SCHOOL_MENU_TAGS = {
    "찹쌀밥": ("쌀", "밥", ("곡류",)),
    "흰쌀밥": ("쌀", "밥", ("곡류",)),
    "쇠고기양팟국": ("쇠고기", "국", ("단백질", "채소")),
    "달걀당근볶음": ("달걀", "볶음", ("단백질", "채소")),
    "청경채나물": ("채소", "무침", ("채소",)),
    "배추김치": ("채소", "김치", ("채소",)),
    "돼지두루치기": ("돼지고기", "볶음", ("단백질",)),
    "두부소보로덮밥": ("두부", "덮밥", ("단백질", "곡류")),
}

# Draft food-group rules for school menus not in SCHOOL_MENU_TAGS (#79 기본 A).
# Used only for the food-group line, never for meal overlap (main_category stays
# None, so candidate filtering is unchanged). R5 reviews these rules.
# Potato and sweet potato count as grains (Korean food guide).
_GROUP_EXCEPTIONS = {
    "떡갈비": ("단백질",),
    "콩나물": ("채소",),
    "숙주나물": ("채소",),
}
_GROUP_KEYWORDS = {
    "유제품": ("우유", "요구르트", "요거트", "요플레", "치즈"),
    "곡류": (
        "밥",
        "죽",
        "국수",
        "우동",
        "스파게티",
        "파스타",
        "떡",
        "빵",
        "토스트",
        "누룽지",
        "시리얼",
        "감자",
        "고구마",
        "옥수수",
        "수제비",
        "칼국수",
        "라면",
        "만두",
    ),
    "단백질": (
        "닭",
        "돼지",
        "쇠고기",
        "소고기",
        "고기",
        "불고기",
        "제육",
        "돈육",
        "돈가스",
        "돈까스",
        "햄",
        "소시지",
        "생선",
        "고등어",
        "갈치",
        "삼치",
        "연어",
        "동태",
        "명태",
        "대구",
        "오징어",
        "새우",
        "어묵",
        "멸치",
        "조기",
        "꽁치",
        "참치",
        "달걀",
        "계란",
        "메추리알",
        "두부",
        "콩",
        "유부",
        "낙지",
        "주꾸미",
        "쭈꾸미",
        "조개",
        "홍합",
        "바지락",
        "미트볼",
        "너겟",
        "까스",
        "갈비",
        "장조림",
    ),
    "채소": (
        "나물",
        "김치",
        "깍두기",
        "무침",
        "샐러드",
        "채소",
        "야채",
        "시금치",
        "숙주",
        "배추",
        "오이",
        "당근",
        "브로콜리",
        "버섯",
        "호박",
        "양배추",
        "미역",
        "다시마",
        "고사리",
        "도라지",
        "가지",
        "피망",
        "파프리카",
        "양파",
        "연근",
        "우엉",
        "무국",
        "무생채",
        "단무지",
        "상추",
        "부추",
        "청경채",
        "김자반",
        "김구이",
    ),
    "과일": (
        "사과",
        "오렌지",
        "바나나",
        "포도",
        "딸기",
        "수박",
        "참외",
        "키위",
        "파인애플",
        "복숭아",
        "메론",
        "멜론",
        "과일",
        "망고",
        "블루베리",
        "자두",
        "체리",
        "방울토마토",
    ),
}
# Short fruit words that also appear inside other menus ("배추", "감귤주스"):
# a fruit only when they are the whole menu name.
_WHOLE_NAME_FRUITS = {"배", "감", "귤"}
# Milk and yogurt drinks count as dairy only, whatever flavour comes first.
_DAIRY_DRINKS = ("우유", "요구르트", "요거트", "요플레")
# Parts of a name that contain a keyword but do not mean it: 떡갈비 is meat
# (not rice cake), 콩나물 is a vegetable (not soybean protein).
_NOT_THE_KEYWORD = (("떡갈비", "갈비"), ("콩나물", "나물"))
_PAREN = re.compile(r"\([^)]*\)")


def food_groups_by_rule(name: Any) -> tuple[str, ...] | None:
    """Draft food groups from a school menu name; None when no rule matches.

    Text in parentheses is ignored ("요구르트(딸기)" is a dairy item, "닭갈비(국내산)"
    is chicken). A guess, not a review: callers mark it ``food_group_source: "rule"``.
    """
    if not isinstance(name, str):
        return None
    key = _PAREN.sub("", _menu_key(name)).strip()
    if not key:
        return None
    if key in _GROUP_EXCEPTIONS:
        return _GROUP_EXCEPTIONS[key]
    if key in _WHOLE_NAME_FRUITS:
        return ("과일",)
    if any(word in key for word in _DAIRY_DRINKS):
        # Flavoured milk or yogurt ("딸기우유", "바나나요구르트"): one dairy
        # item, not a fruit serving.
        return ("유제품",)
    for part, replacement in _NOT_THE_KEYWORD:
        key = key.replace(part, replacement)
    groups = {group for group, words in _GROUP_KEYWORDS.items() if any(w in key for w in words)}
    if "빵" in key:
        groups.discard("과일")  # "메론빵", "딸기잼빵": bread, not fruit
    return tuple(sorted(groups)) or None


_MENU_SUFFIX = re.compile(
    r"\s*(?:[①-⑲]+|\(\d{1,2}(?:[.,\s]+\d{1,2})*\.?\)|"
    r"\d{1,2}(?:[.,\s]+\d{1,2})+\.?|\d{1,2}\.|\(송파\)|[★♣●]+)\s*$"
)


def _menu_key(name: str) -> str:
    # Keep these characters distinguishable before Unicode folds ⑤ into 5.
    while suffix := _MENU_SUFFIX.search(name):
        name = name[: suffix.start()]
    return "".join(normalize("NFKC", name).split()).strip("★♣●")


def _check_items(items: Any, confirmed_empty: Any = False) -> None:
    """A confirmed lunch row needs items that each name a menu.

    An empty list is allowed only when the parent confirmed the day had no meal
    (``confirmed_empty: true``); otherwise an empty list is a malformed row.
    """
    if confirmed_empty is True and items == []:
        return
    if not isinstance(items, list) or not items:
        raise ValueError("confirmed lunch requires a non-empty items list")
    for item in items:
        name = item.get("menu") if isinstance(item, Mapping) else None
        if not isinstance(name, str) or not name.strip():
            raise ValueError("confirmed lunch items require a menu name")


def build_school_meal(
    schedules: Iterable[Mapping[str, Any]],
    *,
    source_id: str,
    meal_date: date,
    allergies: Iterable[str] = (),
    menu_tags: Mapping[str, tuple[str, str, tuple[str, ...]]] | None = None,
) -> dict[str, Any]:
    """Use only confirmed lunch for the exact selected school and schedule variant."""
    day = meal_date.isoformat()
    result: dict[str, Any] = {
        "source_id": source_id,
        "date": day,
        "meal": "lunch",
        "status": "none",
        "items": [],
    }
    matches = [
        record
        for record in schedules
        if source_id
        and record.get("source_id") == source_id
        and record.get("date") == day
        and record.get("meal") == "lunch"
        and record.get("confirmed") is True
    ]
    if not matches:
        return result
    # Reject malformed rows first, so the outcome never depends on whether a
    # valid row for the same day happens to be present.
    for record in matches:
        _check_items(record.get("items"), record.get("confirmed_empty"))
    meal = matches[0]
    if any(record.get("items") != meal.get("items") for record in matches[1:]):
        # Stored rows disagree: none of them can be trusted. Continue the plan as
        # "급식 정보 없음" (plan 11/24, graph C) and say why, instead of stopping.
        return {**result, "reason": "conflicting_records"}
    items = meal["items"]
    if not items:
        # The parent confirmed there was no meal that day (holiday, closure).
        # Distinct from "no data": nothing to overlap with, nothing to report.
        return {**result, "reason": "confirmed_no_meal"}

    avoid = allergens.normalize_all(allergies)
    mapping = SCHOOL_MENU_TAGS if menu_tags is None else menu_tags
    for item in items:
        name = item["menu"]
        tags = mapping.get(_menu_key(name))
        numbers = item.get("allergy_numbers")
        if (
            not isinstance(numbers, list)
            or not numbers
            or any(type(number) is not int or number not in LUNCH_ALLERGENS for number in numbers)
        ):
            numbers = None
        if tags:
            food_groups, group_source = list(tags[2]), "reviewed"
        else:
            guessed = food_groups_by_rule(name)
            food_groups = list(guessed) if guessed else None
            group_source = "rule" if guessed else None
        result["items"].append(
            {
                "menu": name,
                "main_category": tags[0] if tags else None,
                "cooking_type": tags[1] if tags else None,
                "food_groups": food_groups,
                "food_group_source": group_source,
                "allergy_numbers": sorted(set(numbers)) if numbers is not None else None,
                "allergen_matches": (
                    sorted(allergens.hits([LUNCH_ALLERGENS[n] for n in numbers], avoid))
                    if numbers is not None
                    else None
                ),
            }
        )
    mapped = sum(item["main_category"] is not None for item in result["items"])
    if mapped == len(result["items"]):
        result["status"] = "cached" if meal.get("cached") is True else "ok"
    else:
        result["status"] = "partial" if mapped else "mapping_failed"
    return result


# ---- Graph C conversion (C2 NEIS, C5 schedule photo -> C6 draft -> C7 rows) -------

MEAL_LABELS = {
    "점심": "lunch",
    "중식": "lunch",
    "저녁": "dinner",
    "석식": "dinner",
    "간식": "snack",
    "오전간식": "am_snack",
    "오후간식": "pm_snack",
}
STORED_MEALS = frozenset(MEAL_LABELS.values())

_CIRCLED = {chr(0x2460 + i): i + 1 for i in range(20)}  # ① .. ⑳
_MARK_ONLY = re.compile(r"^[\s\d.,()①-⑳]+$")
_NEIS_TRAILING = re.compile(r"\s*\(\s*\d{1,2}(?:\s*[.,]\s*\d{1,2})*\s*\.?\s*\)\s*$")
_NEIS_DOTTED_TRAILING = re.compile(r"(?<![0-9.,])\s*(?:[0-9]+\.)+\s*$")
_NUMBER_GROUP = re.compile(r"\s*\(\s*\d[\d\s.,]*\)\s*$")
_BR = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)


def meal_from_label(label: Any) -> str | None:
    """Map known labels; leave unknown labels for parent confirmation."""
    if not isinstance(label, str):
        return None
    return MEAL_LABELS.get("".join(label.split()))


def parse_allergy_marking(raw: Any) -> list[int] | None:
    """Allergy numbers printed next to a menu ('⑤⑥', '(5.6.16)', '5.6.16.').

    Returns sorted unique numbers, or None when there is no marking, the text is
    not a pure marking, or any number is outside the standard 1~19 list. None is
    "unconfirmed", never "contains nothing".
    """
    if not isinstance(raw, str) or not raw.strip() or not _MARK_ONLY.match(raw):
        return None
    circled = [_CIRCLED[ch] for ch in raw if ch in _CIRCLED]
    # Whole digit runs: "119" is one out-of-range number, not 11 and 9.
    tokens = re.findall(r"\d+", raw)
    if circled and tokens:
        return None  # mixed notation ("⑤(6)"): unconfirmed, not merged
    if any(len(token) > 2 for token in tokens):
        return None  # out of range; also avoids int() on a huge digit run
    numbers = circled + [int(token) for token in tokens]
    if not numbers or any(n not in LUNCH_ALLERGENS for n in numbers):
        return None
    return sorted(set(numbers))


def parse_neis_dishes(ddish_nm: Any) -> list[dict[str, Any]]:
    """Split NEIS ``DDISH_NM`` ('흰쌀밥 <br/>소고기미역국 (5.6.16)<br/>마파두부# (5.6)').

    Each item keeps the original text in ``raw``. A dish printed without numbers
    gets ``allergy_numbers: None`` (unconfirmed, team decision pending on #65).
    """
    if not isinstance(ddish_nm, str):
        return []
    items = []
    for part in _BR.split(ddish_nm):
        raw = part.strip()
        if not raw:
            continue
        name, numbers = raw, None
        found = _NEIS_TRAILING.search(raw) or _NEIS_DOTTED_TRAILING.search(raw)
        if found and found.start() > 0:
            numbers = parse_allergy_marking(found.group(0))
            if numbers is not None:
                name = raw[: found.start()]
                # "고등어구이 (7)(13)": another number group is left. Reading only
                # the last one would drop 7 as if confirmed, so keep it unconfirmed.
                # Any further number-like group, valid or not ("(25)"), means the
                # list is incomplete: strip it from the name, keep numbers unconfirmed.
                while (
                    more := _NUMBER_GROUP.search(name) or _NEIS_DOTTED_TRAILING.search(name)
                ) and more.start() > 0:
                    name = name[: more.start()]
                    numbers = None
        name = name.strip().strip("#*★♣●").strip()
        items.append({"menu": name or raw, "allergy_numbers": numbers, "raw": raw})
    return items


def draft_from_schedule_vision(
    vision: Mapping[str, Any], *, standard_numbers_confirmed: bool = False
) -> dict[str, Any]:
    """R1 schedule Vision output → C6 draft for the parent to confirm.

    - ``date`` is filled only when year, month and day are all known.
    - ``meal`` is None for unknown labels (ask in C6).
    - Allergy numbers are parsed only when the parent (or R1 legend) confirmed the
      schedule uses the standard 1~19 numbers; otherwise every menu gets None
      (#52 handling_rules: childcare schedules may use their own numbering).
    - Cells that need review, an unknown period and cropped ranges are listed so
      the confirmation cannot complete until each is answered.
    """
    period = vision.get("period") or {}
    year, month = period.get("year"), period.get("month")
    cells = []
    for cell in vision.get("cells") or []:
        day = cell.get("day")
        when = None
        if isinstance(year, int) and isinstance(month, int) and isinstance(day, int):
            try:
                when = date(year, month, day).isoformat()
            except ValueError:
                when = None
        menus = cell.get("menus")
        if isinstance(menus, list):
            menus = [
                {
                    "name": m.get("name"),
                    "allergy_numbers": (
                        parse_allergy_marking(m.get("allergy_marking_raw"))
                        if standard_numbers_confirmed
                        else None
                    ),
                    "allergy_marking_raw": m.get("allergy_marking_raw"),
                }
                for m in menus
                if isinstance(m, Mapping)
            ]
        else:
            menus = None
        meal = meal_from_label(cell.get("meal_label"))
        needs_review = cell.get("status") != "read" or when is None or meal is None or menus is None
        cells.append(
            {
                "cell_id": cell.get("cell_id"),
                "date": when,
                "meal": meal,
                "meal_label": cell.get("meal_label"),
                "menus": menus,
                "needs_review": needs_review,
                "reason_codes": list(cell.get("reason_codes") or []),
            }
        )
    issues = [dict(i) for i in vision.get("image_issues") or [] if isinstance(i, Mapping)]
    return {
        "period": {"year": year, "month": month},
        "cells": cells,
        "image_issues": issues,
        "standard_numbers_confirmed": standard_numbers_confirmed,
        "not_target": any(i.get("reason_code") == "not_target" for i in issues),
    }


def draft_from_neis(rows: Any) -> dict[str, Any]:
    """R6 ``fetch_neis_meals`` rows → C6 draft (same shape as the photo draft).

    PM decision (#52): NEIS lunches also go through parent confirmation. NEIS uses
    the standard 1~19 numbers, so parsed numbers are kept; a dish without numbers
    stays ``None`` (unconfirmed). A row with a bad date, an unknown meal or no
    items is marked ``needs_review`` instead of being guessed. Days with no row
    (no school lunch) produce no cell.
    """
    cells = []
    months = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, Mapping):
            continue
        when = row.get("date")
        try:
            day = date.fromisoformat(when) if isinstance(when, str) else None
        except ValueError:
            day = None
        meal = row.get("meal") if row.get("meal") in STORED_MEALS else None
        items = row.get("items")
        menus = None
        if isinstance(items, list) and items:
            menus = [
                {
                    "name": item.get("menu"),
                    "allergy_numbers": item.get("allergy_numbers"),
                    "allergy_marking_raw": item.get("raw"),
                }
                for item in items
                if isinstance(item, Mapping)
            ]
        if day is not None:
            months.add((day.year, day.month))
        cells.append(
            {
                "cell_id": f"neis:{when}:{row.get('meal')}",
                "date": day.isoformat() if day else None,
                "meal": meal,
                "meal_label": row.get("meal"),
                "menus": menus,
                "needs_review": day is None or meal is None or not menus,
                "reason_codes": [],
            }
        )
    year, month = next(iter(months)) if len(months) == 1 else (None, None)
    return {
        "period": {"year": year, "month": month},
        "cells": cells,
        "image_issues": [],
        "standard_numbers_confirmed": True,
        "not_target": False,
    }


def rows_from_confirmation(
    confirmation: Mapping[str, Any], *, source_id: str
) -> list[dict[str, Any]]:
    """Parent-confirmed C6 answer → rows that ``build_school_meal`` reads (C7 save).

    Rejects anything ambiguous instead of guessing: a missing or invalid date,
    an unknown meal, a menu without a name, numbers outside 1~19, or an empty
    cell that the parent did not mark ``confirmed_empty``.
    """
    if not isinstance(source_id, str) or not source_id:
        raise ValueError("source_id is required")
    rows = []
    seen = set()
    for cell in confirmation.get("cells") or []:
        when = cell.get("date")
        try:
            day = date.fromisoformat(when).isoformat() if isinstance(when, str) else None
        except ValueError:
            day = None
        if day is None:
            raise ValueError("confirmed cell requires a YYYY-MM-DD date")
        meal = cell.get("meal")
        if meal not in STORED_MEALS:
            raise ValueError("confirmed cell requires a known meal")
        if (day, meal) in seen:
            raise ValueError("one confirmed cell per date and meal")
        seen.add((day, meal))
        menus = cell.get("menus")
        empty = cell.get("confirmed_empty") is True
        if empty:
            if menus not in ([], None):
                raise ValueError("confirmed_empty cell must not list menus")
            items = []
        else:
            if not isinstance(menus, list) or not menus:
                raise ValueError("cell needs menus or confirmed_empty")
            items = []
            for menu in menus:
                name = menu.get("name") if isinstance(menu, Mapping) else None
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("confirmed menu requires a name")
                numbers = menu.get("allergy_numbers")
                if numbers is not None and (
                    not isinstance(numbers, list)
                    or not numbers
                    or any(type(n) is not int or n not in LUNCH_ALLERGENS for n in numbers)
                ):
                    raise ValueError("allergy_numbers must be null or standard numbers")
                items.append(
                    {
                        "menu": name.strip(),
                        "allergy_numbers": sorted(set(numbers)) if numbers else None,
                    }
                )
        row = {
            "source_id": source_id,
            "date": day,
            "meal": meal,
            "confirmed": True,
            "items": items,
        }
        if empty:
            row["confirmed_empty"] = True
        rows.append(row)
    return rows
