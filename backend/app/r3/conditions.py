"""Parse and check family conditions once, at the boundary.

Anything that cannot be interpreted safely is kept as a confirmation item instead
of being ignored: an allergy string that is not a known code, an exclusion that
is neither an allergen nor a known ingredient, a missing allergy status, or a
product label without an explicit allergen list.
"""

from dataclasses import dataclass, field
from typing import Any

from app.r3 import allergens
from app.r3.catalog import APPLIANCES, Catalog

DEFAULT_SERVINGS = {"adults": 2, "children": 1}
ALLERGY_STATUSES = ("known", "unknown")


@dataclass(frozen=True)
class Conditions:
    avoid: frozenset[str]
    excluded_ids: frozenset[str]
    unresolved_allergies: tuple[str, ...]
    unresolved_exclusions: tuple[str, ...]
    allergy_status: str  # known | unknown | missing
    preferences: dict[str, Any]
    servings: dict[str, int]
    appliances: frozenset[str] | None
    challenge_vegetable: str | None
    school_meal: dict[str, Any]
    labels: dict[str, frozenset[str]] = field(default_factory=dict)  # valid confirmed only


def _label_codes(label: Any) -> frozenset[str] | None:
    """Allergen codes of a usable confirmed label, else None."""
    if not isinstance(label, dict) or label.get("status") != "confirmed":
        return None
    if not label.get("product_id") or not isinstance(label.get("allergens"), list):
        return None
    try:
        return allergens.normalize_all(label["allergens"])
    except allergens.UnknownAllergen:
        return None


def parse(raw: dict[str, Any], catalog: Catalog) -> Conditions:
    avoid: set[str] = set()
    unresolved_allergies = []
    for value in raw.get("allergies") or []:
        try:
            avoid.add(allergens.normalize(value))
        except allergens.UnknownAllergen:
            unresolved_allergies.append(value)

    excluded: set[str] = set()
    unresolved_exclusions = []
    for value in raw.get("required_exclusions") or []:
        try:
            avoid.add(allergens.normalize(value))
            continue
        except allergens.UnknownAllergen:
            pass
        ingredient_id = catalog.id_for_name(value)
        if ingredient_id:
            excluded.add(ingredient_id)
        else:
            unresolved_exclusions.append(value)

    status = raw.get("allergy_status")
    if status is None and "allergy_unknown" in raw:  # older key from early drafts
        status = "unknown" if raw["allergy_unknown"] else "known"
    if status not in ALLERGY_STATUSES:
        status = "missing"

    preferences = dict(raw.get("preferences") or {})
    servings = {**DEFAULT_SERVINGS, **(raw.get("servings") or {})}
    codes = raw.get("appliances")
    appliances = None if codes is None else frozenset(APPLIANCES.get(c, c) for c in codes)

    vegetable = (raw.get("challenge") or {}).get("vegetable")
    if preferences.get("skip_challenge_today") or servings["children"] == 0:
        vegetable = None

    labels = {}
    for ingredient_id, label in (raw.get("product_labels") or {}).items():
        codes_ = _label_codes(label)
        if codes_ is not None:
            labels[ingredient_id] = codes_

    return Conditions(
        avoid=frozenset(avoid),
        excluded_ids=frozenset(excluded),
        unresolved_allergies=tuple(unresolved_allergies),
        unresolved_exclusions=tuple(unresolved_exclusions),
        allergy_status=status,
        preferences=preferences,
        servings=servings,
        appliances=appliances,
        challenge_vegetable=vegetable,
        school_meal=dict(raw.get("school_meal") or {}),
        labels=labels,
    )
