"""Kitchen wording for gram amounts on the recipe screen — display only.

Recipes converted from 식품안전나라 give seasonings in grams ("포도씨유 12g"), which a
parent cannot measure without a scale. This adds a spoon reading next to the grams.
The amounts themselves (``min``/``max``, shortage math) never change.

Basis: the source's own convention. Of the 112 source lines that give both grams and a
spoon (e.g. "올리브유 10g(2작은술)", "설탕 5g(1작은술)"), most use 1큰술 = 15g and
1작은술 = 5g, so a reading is always "약" (density differs by food). Water and broth are
shown in ml (1g = 1ml). Use the recipe’s own count when its ingredient and weight match.
"""

import json
import math
import re
from fractions import Fraction
from functools import cache
from pathlib import Path

TABLESPOON_G = 15  # 1큰술 (식품안전나라 원문 표기 기준)
TEASPOON_G = 5  # 1작은술
LARGEST_SPOON_G = 60  # above 4큰술 a scale or cup reads better than spoons
WATER = ("물", "생수", "육수", "채수")
MILK = ("우유", "두유")  # above 4큰술: about the same ml (the source writes 15g = 1큰술)
# Seasonings, oils and liquids measured by spoon. Names are matched by their ending, so
# 청경채·당근 are not caught by 청·당; 다진 마늘 is minced, unlike a whole 마늘 clove.
SPOON_ENDINGS = (
    *("유", "기름", "오일", "간장", "소금", "설탕", "식초", "즙", "액젓", "소스", "가루"),
    *("깨", "버터", "크림", "마요네즈", "꿀", "물엿", "올리고당", "요리당", "조청", "청"),
    *("후추", "케첩", "된장", "고추장", "쌈장", "춘장", "맛술", "청주", "미림", "전분"),
)
# Dry seasonings under ¼작은술 read as "한 꼬집" (no official grams; display only).
DRY_ENDINGS = ("소금", "후추", "가루", "설탕")
MINCED = ("다진 마늘", "다진마늘", "다진 생강", "다진생강", "다진 파", "다진 대파")


def _grams(value: float) -> str:
    """The source amount as is (up to two decimals), so the grams are never rounded."""
    return f"{round(value, 2):g}g"


def _spoons(value: float) -> str | None:
    """Nearest ½ spoon: 큰술 from 1큰술, 작은술 below; None below ¼작은술."""
    if value >= TABLESPOON_G:
        unit, size = "큰술", TABLESPOON_G
    else:
        unit, size = "작은술", TEASPOON_G
    halves = math.floor(value / size * 2 + 0.5)  # half up: 1.25g is ½작은술, not 약간
    if halves == 0:
        return None
    return kitchen_number(halves / 2, unit)


def _is_water(name: str) -> bool:
    return name in WATER or name.endswith("육수")


def _spoonable(name: str) -> bool:
    return name.startswith(MINCED) or name.endswith(SPOON_ENDINGS)


def household_reading(name: str, unit: str, low: float | None, high: float | None) -> str | None:
    """'약 2작은술 반 (12g)', '한 꼬집 (0.3g)', '300ml' (water) or None to show as is."""
    if unit in {"약간", "적당량"}:
        return unit
    if unit not in {"g", "ml"} and low is not None and low == high and low % 1:
        return kitchen_number(low, unit)
    if unit != "g" or low is None or high is None:
        return None
    if _is_water(name):
        return f"{round(low):g}ml" if round(low) == round(high) else f"{round(low)}~{round(high)}ml"
    if name.endswith(MILK) and high > LARGEST_SPOON_G:
        ml = f"{round(low)}" if round(low) == round(high) else f"{round(low)}~{round(high)}"
        return f"약 {ml}ml"
    if name.endswith(("밀가루", "베이킹파우더", "베이킹소다")):
        return None
    if not _spoonable(name) or high > LARGEST_SPOON_G:
        return None
    grams = _grams(low) if _grams(low) == _grams(high) else f"{_grams(low)}~{_grams(high)}"
    lo, hi = _spoons(low), _spoons(high)
    small = "한 꼬집" if name.endswith(DRY_ENDINGS) else "약간"  # under ¼작은술
    if hi is None:
        return f"{small} ({grams})"
    if lo is None:
        return f"{small}~약 {hi} ({grams})"
    return f"약 {hi if lo == hi else f'{lo}~{hi}'} ({grams})"


def kitchen_number(value: float, unit: str) -> str:
    whole = int(value)
    part = round(value - whole, 2)
    if part == 0.5:
        return f"{whole}{unit} 반" if whole else f"반 {unit}"
    fraction = {0.25: "1/4", 0.33: "1/3", 0.67: "2/3", 0.75: "3/4"}.get(part)
    if fraction:
        return (f"{whole} " if whole else "") + fraction + unit
    return f"{value:g}{unit}"


@cache
def _source_measures():
    """Read only explicit single-ingredient equivalents, never infer a pack size."""
    path = Path(__file__).parent / "data/imports/foodsafety_drafts.json"
    measures = {}
    for recipe in json.loads(path.read_text(encoding="utf-8")):
        menu = f"F{int(recipe['source']['rcp_seq']):04d}"
        for ingredient in recipe["ingredients"]:
            amount = ingredient.get("amount") or {}
            if amount.get("unit") != "g" or not amount.get("value"):
                continue
            match = re.fullmatch(
                r"(\d+(?:[./]\d+)?)\s*(개|알|마리|쪽|장|모|대|줄기|공기|큰술|작은술)",
                (ingredient.get("note") or "").strip(),
            )
            if not match:
                continue
            n, unit = match.groups()
            key = menu, ingredient["name"], amount["value"]
            if key in measures or n.endswith("/0"):
                measures[key] = None
            else:
                measures[key] = float(Fraction(n)), unit
    return measures


def kitchen_amounts(rows, combo, factor):
    """Apply each recipe's own scale once, after merging duplicate ingredient rows."""
    precision = any(
        word in combo["name"]
        for word in ("케이크", "쿠키", "머핀", "빵", "마카롱", "타르트", "스콘", "푸딩", "카스텔라")
    )
    weights = {}
    for item in combo["ingredients"]:
        amount = item["amount"]
        if amount["unit"] == "g" and "fixed" in amount:
            key = item["ingredient_id"]
            weights[key] = amount["fixed"]["min"] if key not in weights else None
    for row in rows:
        name, unit, low = row["name"], row["unit"], row["min"]
        if low is None or low != row["max"] or low <= 0 or precision:
            continue
        count = low
        if unit == "g":
            grams = weights.get(row["ingredient_id"])
            source = _source_measures().get((combo["combo_id"], name, grams))
            if not grams or round(grams * factor, 2) != low:
                continue
            if source:
                count, unit = source
                count *= factor
            elif name in {"달걀", "계란"}:
                # Whole eggs only. Fallback from the source's 50g per egg (not whites/yolks).
                count, unit = low / 50, "개"
            else:
                continue
        if unit in {"마리", "알", "장", "쪽"} or (
            unit == "개"
            and name
            in {
                "달걀",
                "계란",
                "메추리알",
                "방울토마토",
                "마늘",
                "삶은 달걀",
                "새우",
                "칵테일새우",
                "딸기",
                "미니새송이버섯",
            }
        ):
            whole = math.ceil(round(count, 8))
            row.update(unit=unit, min=whole, max=whole)
        elif row["unit"] == "g":
            # Keep the measured grams for stock and for fractional cuts.
            if unit == "줄기":
                count = math.ceil(count)
            elif unit in {"큰술", "작은술"}:
                count = math.floor(count * 2 + 0.5) / 2
            else:
                count = math.floor(count * 4 + 0.5) / 4
            if count:
                row["reading"] = f"약 {kitchen_number(count, unit)} ({_grams(low)})"
