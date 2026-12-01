"""Which rows of a reviewed menu apply under the given conditions.

Optional ingredients are never dropped: their step text says "있으면" and stays,
so an unsafe optional ingredient blocks the whole menu (rules.py).
Only the challenge options that were not chosen are left out.
"""

import copy
from typing import Any

from app.planning.conditions import Conditions


def active_rows(combo: dict[str, Any], cond: Conditions) -> list[dict[str, Any]]:
    rows = []
    for row in combo["ingredients"]:
        if row["role"] == "challenge":
            if row["name"] == cond.challenge_vegetable:
                rows.append(row)
            continue
        if row["role"] == "child_finish" and cond.servings["children"] == 0:
            continue
        if row["role"] == "adult_finish" and cond.servings["adults"] == 0:
            continue
        rows.append(row)
    return rows


def challenge_option(combo: dict[str, Any], vegetable: str | None) -> dict[str, Any] | None:
    if vegetable is None:
        return None
    for option in combo["challenge_slot"]["options"]:
        if option["vegetable"] == vegetable:
            return copy.deepcopy(option)
    return None
