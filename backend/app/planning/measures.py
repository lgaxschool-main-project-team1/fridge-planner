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
    # #517: 매실액·두반장·딸기잼·요리술·메이플시럽·토마토페이스트·머스터드 read in spoons too.
    *("액", "장", "잼", "술", "시럽", "페이스트", "머스터드", "머스타드", "액기스", "미소"),
)
# Dry seasonings under ¼작은술 read as "한 꼬집" (no official grams; display only).
DRY_ENDINGS = ("소금", "후추", "가루", "설탕")
# Grams of one piece, for "약 반 개 (80g)". Median of the lines that give both, such as
# "양파 80g(1/2개)", in 농촌진흥청 한식요리정보 (data.go.kr 15137355) and 식품안전나라 recipes.
# Only names with three or more such lines that mostly agree (60% within a quarter of the
# median) are listed, so 토마토 (2 lines) and 표고버섯 (dried and fresh mixed) stay in grams.
PIECES = {
    **{"양파": (160, "개"), "당근": (150, "개"), "오이": (150, "개"), "감자": (160, "개")},
    **{"애호박": (300, "개"), "무": (750, "개"), "사과": (160, "개"), "두부": (320, "모")},
    **{"홍고추": (10, "개"), "청양고추": (10, "개"), "풋고추": (10, "개"), "대파": (30, "뿌리")},
    **{"붉은 고추": (10, "개"), "붉은고추": (10, "개")},
    **{"실파": (10, "뿌리"), "마늘": (5, "쪽"), "생강": (25, "쪽"), "방울토마토": (10, "개")},
    **{"파프리카": (100, "개"), "양상추": (35, "장"), "양배추": (75, "장")},
}
PIECE_ERROR = 0.2  # a rounded piece count further off than this shows grams only
MINCED = ("다진 마늘", "다진마늘", "다진 생강", "다진생강", "다진 파", "다진 대파")


# Small things nobody halves: shown as whole pieces.
WHOLE = frozenset(
    {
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
        "모시조개",
        "관자",
        "대추",
        "밤",
        "은행",
        "정향",
        "통마늘",
    }
)


def _grams(value: float) -> str:
    """Round grams for display while keeping positive sub-gram amounts visible."""
    if 0 < value < 1:
        # One decimal (0.5g × 2/3인분 → 0.3g, not 0.333333g); below 0.05g shows no grams.
        tenth = round(value, 1)
        return f"{tenth:g}g" if tenth else ""
    return f"{math.floor(value + 0.5)}g"


# Liquids the source weighs read in ml, like 물 next to them: 간장 30g is "약 2큰술 (30ml)".
LIQUID_ENDINGS = (
    *("간장", "액젓", "식초", "즙", "맛술", "청주", "미림", "요리술", "정종", "와인"),
    *("물엿", "올리고당", "요리당", "조청", "기름", "오일", "식용유", "매실청", "액", "술"),
    *("시럽", "액기스", "유"),  # 올리브유·포도씨유·우유
)


def _with_grams(text: str, low: float, high: float, name: str = "") -> str:
    lo, hi = _grams(low), _grams(high)
    if not hi:
        return text
    grams = hi if lo in (hi, "") else f"{lo}~{hi}"
    if name.endswith(LIQUID_ENDINGS):
        grams = grams.replace("g", "ml")
    return f"{text} ({grams})"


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


def _pieces(name: str, grams: float) -> str | None:
    """'반 개', '1 1/4개', '2쪽 반' from ``PIECES``; None without a source or a close count."""
    weight, unit = PIECES["파프리카"] if name.endswith("파프리카") else PIECES.get(name, (0, ""))
    if not weight:
        return None
    count = grams / weight
    if count < 1:  # 농촌진흥청 writes "양파 20g(1/8개)", "오이 30g(1/5개)"
        parts = (
            (0.25, 0.5, 1)
            if weight < 50
            else (0.1, 0.125, 0.17, 0.2, 0.25, 0.33, 0.5, 0.67, 0.75, 1)
        )
    elif name == "방울토마토":
        parts = (0, 1)
    else:
        parts = (0, 0.5, 1) if weight < 50 else (0, 0.25, 0.33, 0.5, 0.67, 0.75, 1)
    near = min((int(count) + part for part in parts), key=lambda x: abs(x - count))
    if abs(near - count) > count * PIECE_ERROR:
        return None
    return kitchen_number(near, unit)


def _count_reading(name: str, value: float, unit: str) -> str | None:
    """A scaled count in words a cook uses: 1.25큰술 → '1큰술과 1작은술', 0.41모 → '약 2/5모'."""
    if value == int(value):
        return None
    if unit == "큰술" and value % 1 != 0.5:
        whole, small = int(value), math.floor((value % 1) * 3 + 0.5)
        if value < 1:
            return _count_reading(name, value * 3, "작은술") or f"{value * 3:g}작은술"
        if small == 3:
            return f"약 {whole + 1}큰술"
        return f"약 {whole}큰술과 {small}작은술" if small else f"약 {whole}큰술"
    if unit == "작은술" and value < 0.2:
        return "한 꼬집" if name.endswith(DRY_ENDINGS) else "약간"
    parts = (0, 0.5, 1) if unit == "작은술" and value > 1 else (0, *FRACTIONS, 1)
    near = min((int(value) + part for part in parts), key=lambda x: abs(x - value))
    if not near:
        return "조금"
    about = "" if abs(near - value) < 0.02 else "약 "
    return about + kitchen_number(near, unit)


# Every challenge row is a child's 10~20g bite (all 2,665 reviewed rows).
CHALLENGE_PORTION_G = (10, 20)


def challenge_reading(
    form: str | None, children: int | None, low: float | None = None, high: float | None = None
) -> str | None:
    """The reviewed challenge piece describes one child's portion.

    Only when the row is that portion alone: a recipe that also uses the vegetable merges
    into one larger row, which keeps its kitchen reading.
    """
    if not isinstance(form, str) or not form.strip() or not children:
        return None
    if (low, high) != tuple(g * children for g in CHALLENGE_PORTION_G):
        return None
    return f"아이 1명당 {form}" if children >= 2 else form


def household_reading(name: str, unit: str, low: float | None, high: float | None) -> str | None:
    """'약 2작은술 반 (12g)', '약 반 개 (80g)', '한 꼬집', '300ml' or None to show as is."""
    if unit == "적당량":
        return ""  # #517: to-taste seasoning shows its name only; the steps say how to add it
    if unit == "약간":
        return unit
    if low is None or high is None:
        return None
    if unit == "ml" or (unit == "g" and _is_water(name)):
        lo, hi = math.floor(low + 0.5), math.floor(high + 0.5)
        if 0 < low < 1:
            start, top = round(low, 1), round(high, 1)
            if not top:
                return "약간"
            end = f"{top:g}" if high < 1 else str(hi)
            return f"{end}ml" if not start or start == top else f"{start:g}~{end}ml"
        ml = f"{lo}ml" if lo == hi else f"{lo}~{hi}ml"
        if low == high and hi <= LARGEST_SPOON_G and (spoons := _spoons(low)):
            return f"약 {spoons} ({ml})"  # 1큰술 = 15ml
        return ml if unit == "g" or low != lo or high != hi else None
    if unit != "g":
        if low == high:
            return _count_reading(name, low, unit)
        if low == int(low) and high == int(high):
            return None
        ends = [_count_reading(name, v, unit) or f"{v:g}{unit}" for v in (low, high)]
        return "~".join(ends)
    if name.endswith(MILK) and high > LARGEST_SPOON_G:
        ml = f"{round(low)}" if round(low) == round(high) else f"{round(low)}~{round(high)}"
        return f"약 {ml}ml"
    if low == high and (pieces := _pieces(name, low)):
        return _with_grams(f"약 {pieces}", low, high)
    baking = name.endswith(("밀가루", "베이킹파우더", "베이킹소다"))
    if baking or not _spoonable(name) or high > LARGEST_SPOON_G:
        if low == int(low) and high == int(high):
            return None
        if high < 1:
            return _with_grams("조금", low, high)
        return "약 " + (
            _grams(low) if _grams(low) == _grams(high) else f"{_grams(low)}~{_grams(high)}"
        )
    lo, hi = _spoons(low), _spoons(high)
    small = "한 꼬집" if name.endswith(DRY_ENDINGS) else "약간"  # under ¼작은술
    if hi is None:
        return _with_grams(small, low, high, name)
    if lo is None:
        return _with_grams(f"{small}~약 {hi}", low, high, name)
    return _with_grams(f"약 {hi if lo == hi else f'{lo}~{hi}'}", low, high, name)


FRACTIONS = {
    **{0.1: "1/10", 0.12: "1/8", 0.17: "1/6", 0.2: "1/5", 0.25: "1/4", 0.33: "1/3"},
    **{0.4: "2/5", 0.5: "1/2", 0.67: "2/3", 0.75: "3/4"},
}


def kitchen_number(value: float, unit: str) -> str:
    whole = int(value)
    part = round(value - whole, 2)
    if part == 0.5:
        return f"{whole}{unit} 반" if whole else f"반 {unit}"
    if fraction := FRACTIONS.get(part):
        joint = "와" if whole % 10 in (2, 4, 5, 9) else "과"
        return (f"{whole}{joint} " if whole else "") + fraction + unit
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
            # A source-based replacement must keep its metric unit after scaling.
            weights[key] = (
                amount["fixed"]["min"]
                if key not in weights and "amount_basis" not in item
                else None
            )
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
            elif name in {"달걀", "계란", "삶은 달걀", "삶은달걀"}:
                # Whole eggs only. Fallback from the source's 50g per egg (not whites/yolks).
                count, unit = low / 50, "개"
            else:
                continue
        if unit in {"마리", "알", "장", "쪽"} or (unit == "개" and name in WHOLE):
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
                row["reading"] = _with_grams(f"약 {kitchen_number(count, unit)}", low, low)
