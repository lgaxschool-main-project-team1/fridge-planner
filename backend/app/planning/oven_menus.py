"""Which menu versions really use an oven (#124: preheat is offered for these only)."""

import re
from functools import lru_cache
from typing import Any

from app.planning.catalog import load_catalog

# "오븐용기" is a heat-proof dish that also goes on the stove.
_OVEN_USE = re.compile(r"오븐(?!\s*용기)")


def _uses_oven(combo: dict[str, Any]) -> bool:
    # appliances.required_any_of is not evidence: every converted recipe lists an oven there.
    optional = combo["appliances"].get("optional") or []
    if any(item.get("appliance") == "오븐" for item in optional):
        return True
    finishes = combo["finishes"]
    steps = [*combo["common_steps"], *finishes["adult"], *finishes["child"]]
    return any(_OVEN_USE.search(step["text"]) for step in steps)


@lru_cache(maxsize=1)
def _oven_menu_versions() -> frozenset[tuple[str, int]]:
    catalog = load_catalog(include_imported=True)
    return frozenset((c["combo_id"], c["version"]) for c in catalog.combos if _uses_oven(c))


def plan_uses_oven(plan: dict[str, Any]) -> bool:
    """False for a ready-made substitute and for a menu version the catalog does not know."""
    menu = plan.get("menu") or {}
    return (
        plan.get("status") == "approved"
        and (menu.get("menu_id"), menu.get("version")) in _oven_menu_versions()
    )
