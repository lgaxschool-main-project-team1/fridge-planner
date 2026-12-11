"""Shared challenge vegetable options for converted main menus (#375, PM 2026-12-11).

Converted 식품안전나라 menus have no challenge slot, so a household with a challenge
vegetable got no candidate. With ``ONEEAT_DINNER_REVIEWED_MENUS=on`` the dinner
catalog adds one shared option per vegetable that the team seed already serves
**separately on the plate** (브로콜리·당근·파프리카·애호박). The form, the child
portion and the ingredient row are copied from the seed; only the preparation is
generic, because a separate side does not touch the main recipe. Side-dish forms
(시금치 등) are not copied: they depend on the menu.

A menu that already uses the vegetable (same ingredient ID or the name in a row)
gets no option for it, so the child can tell the separate piece is the challenge.
Allergy and exclusion checks still run on the added row like any other row. The
menu ``status`` and data review are unchanged; R3 confirms this template (#375).
"""

import copy
from typing import Any

from app.planning.catalog import SHARED_CHALLENGE_SOURCE

# Generic preparation for a separate piece, cooked before the main recipe.
PREP = {
    "브로콜리": "요리 시작 전에 끓는 물에 2~3분 데쳐 둔다",
    "당근": "요리 시작 전에 끓는 물에 4~5분 데쳐 둔다",
    "파프리카": "요리 시작 전에 빈 팬에 30초 굽는다",
    "애호박": "요리 시작 전에 팬에 1~2분 굽는다",
}
SERVE = "도전 채소를 접시 한쪽에 따로 놓는다"
# Spellings converted menus use for the same vegetable (R3 #375 review: 브로컬리 9 menus).
SPELLINGS = {"브로콜리": ("브로콜리", "브로컬리")}


def templates(catalog) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """vegetable -> (option, ingredient row), from the first seed menu serving it apart."""
    found: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for combo in sorted(catalog.combos, key=lambda c: (c["combo_id"], c["version"])):
        rows = {r["name"]: r for r in combo["ingredients"] if r["role"] == "challenge"}
        for option in combo["challenge_slot"]["options"]:
            vegetable = option["vegetable"]
            if (
                vegetable in PREP
                and vegetable not in found
                and option.get("placement") == "separate_on_plate"
                and option.get("recognizable") is True
                and vegetable in rows
            ):
                shared = {
                    **copy.deepcopy(option),
                    "prep": PREP[vegetable],
                    "serve": SERVE,
                    "source": SHARED_CHALLENGE_SOURCE,
                }
                found[vegetable] = (shared, copy.deepcopy(rows[vegetable]))
    return found


def _uses(combo: dict[str, Any], vegetable: str, ingredient_id: str) -> bool:
    names = SPELLINGS.get(vegetable, (vegetable,))
    return any(
        row["ingredient_id"] == ingredient_id or any(name in row["name"] for name in names)
        for row in combo["ingredients"]
    )


def attach(catalog, seed_ids: frozenset[str]) -> list[dict[str, Any]]:
    """Catalog menus, with shared options on converted main menus that have none."""
    shared = templates(catalog)
    combos = []
    for combo in catalog.combos:
        if (
            combo["combo_id"] in seed_ids
            or combo["challenge_slot"]["options"]
            or (combo.get("menu_class") or {}).get("course") != "main"
        ):
            combos.append(combo)
            continue
        combo = copy.deepcopy(combo)
        for vegetable, (option, row) in shared.items():
            if _uses(combo, vegetable, row["ingredient_id"]):
                continue
            combo["challenge_slot"]["options"].append(copy.deepcopy(option))
            combo["ingredients"].append(copy.deepcopy(row))
        if combo["challenge_slot"]["options"]:
            combo["challenge_slot"]["recognizable"] = True
        combos.append(combo)
    return combos
