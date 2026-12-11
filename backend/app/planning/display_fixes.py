"""Load-time fixes for converted 식품안전나라 menus (#386).

The stored recipes stay as converted: a changed name or step would no longer match the
content hash of its data review. So these fixes run after every review is attached.
"""

import re
from typing import Any

from app.planning import allergens

# combo_id -> name shown instead of a typo in the source.
NAMES = {
    "F0468": "L.A갈비구이",  # source: L..A갈비구이 (its steps say L.A 갈비)
    "F2965": "브로콜리견과류볶음",  # source: 브로콜리견과류복음
}

# Hidden menu -> the same recipe that stays listed. The source registered it twice.
DUPLICATES = {
    "F0775": "F0221",  # 구운주먹밥: same amounts
    "F0774": "F0224",  # 봄주먹밥: the kept one has the 두부·청양고추 amounts
    "F0225": "F0776",  # 깻잎장아찌롤: the kept one has the reviewed child split
    "F0779": "F0269",  # 효종갱: the kept one has the 전복·표고버섯 amounts
    "F0919": "F0788",  # 버섯 리조또: same amounts
    "F1034": "F0807",  # 가지볶음: same amounts
    "F2957": "F3064",  # 바지락 맑은국: the kept one has the water amount
}


def _clean_step(text: str) -> str:
    """One line without the source's column breaks; a doubled final period becomes one."""
    return re.sub(r"(?<!\.)\.\.$", ".", " ".join(text.split()))


def apply(combos: list[dict[str, Any]], ingredients: list[dict[str, Any]]) -> None:
    """Fix converted menus and ingredients in place."""
    for combo in combos:
        combo["name"] = NAMES.get(combo["combo_id"], combo["name"])
        for steps in (combo["common_steps"], *combo["finishes"].values()):
            for step in steps:
                step["text"] = _clean_step(step["text"])
    # 칵테일새우 and 칵테일 새우 are one food judged twice: both get every code found.
    codes: dict[str, set[str]] = {}
    for item in ingredients:
        codes.setdefault("".join(item["name"].split()), set()).update(item["allergens"])
    for item in ingredients:
        found = codes["".join(item["name"].split())]
        if not found <= set(item["allergens"]):
            item["allergens"] = sorted(found, key=allergens.normalize)
