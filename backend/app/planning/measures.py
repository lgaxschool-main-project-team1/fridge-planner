"""Kitchen wording for gram amounts on the recipe screen — display only.

Recipes converted from 식품안전나라 give seasonings in grams ("포도씨유 12g"), which a
parent cannot measure without a scale. This adds a spoon reading next to the grams.
The amounts themselves (``min``/``max``, shortage math) never change.

Basis: the source's own convention. Of the 112 source lines that give both grams and a
spoon (e.g. "올리브유 10g(2작은술)", "설탕 5g(1작은술)"), most use 1큰술 = 15g and
1작은술 = 5g, so a reading is always "약" (density differs by food). Water and broth are
shown in ml (1g = 1ml). Count foods (양파, 달걀) stay in grams: no basis per piece.
"""

import math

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
    whole, half = divmod(halves, 2)
    return f"{whole or ''}{'½' if half else ''}{unit}"


def _is_water(name: str) -> bool:
    return name in WATER or name.endswith("육수")


def _spoonable(name: str) -> bool:
    return name.startswith(MINCED) or name.endswith(SPOON_ENDINGS)


def household_reading(name: str, unit: str, low: float | None, high: float | None) -> str | None:
    """'약 2½작은술 (12g)', '한 꼬집 (0.3g)', '300ml' (water) or None to show as is."""
    if unit != "g" or low is None or high is None:
        return None
    if _is_water(name):
        return f"{round(low):g}ml" if round(low) == round(high) else f"{round(low)}~{round(high)}ml"
    if name.endswith(MILK) and high > LARGEST_SPOON_G:
        ml = f"{round(low)}" if round(low) == round(high) else f"{round(low)}~{round(high)}"
        return f"약 {ml}ml"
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
