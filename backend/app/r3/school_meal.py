"""Normalize confirmed school lunch for dinner overlap and food-group reporting."""

import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any
from unicodedata import normalize

from app.r3 import allergens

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

_MENU_SUFFIX = re.compile(
    r"\s*(?:[①-⑲]+|\(\d{1,2}(?:[.,\s]+\d{1,2})*\.?\)|"
    r"\d{1,2}(?:[.,\s]+\d{1,2})+\.?|\d{1,2}\.|\(송파\)|[★♣●]+)\s*$"
)


def _menu_key(name: str) -> str:
    # Keep these characters distinguishable before Unicode folds ⑤ into 5.
    while suffix := _MENU_SUFFIX.search(name):
        name = name[: suffix.start()]
    return "".join(normalize("NFKC", name).split()).strip("★♣●")


def _check_items(items: Any) -> None:
    """A confirmed lunch row needs a non-empty list of items that each name a menu."""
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
        _check_items(record.get("items"))
    meal = matches[0]
    if any(record.get("items") != meal.get("items") for record in matches[1:]):
        # Stored rows disagree: none of them can be trusted. Continue the plan as
        # "급식 정보 없음" (plan 11/24, graph C) and say why, instead of stopping.
        return {**result, "reason": "conflicting_records"}
    items = meal["items"]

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
        food_groups = list(tags[2]) if tags else None
        result["items"].append(
            {
                "menu": name,
                "main_category": tags[0] if tags else None,
                "cooking_type": tags[1] if tags else None,
                "food_groups": food_groups,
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
