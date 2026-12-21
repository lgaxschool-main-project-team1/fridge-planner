"""Parse and check family conditions once, at the boundary.

Anything that cannot be interpreted safely is kept as a confirmation item instead
of being ignored: an allergy string that is not a known code, an exclusion that
is neither an allergen nor a known ingredient, a missing allergy status, a product
label without an explicit allergen list, or a field of the wrong type. Wrong types
never fall back to "no allergies"; they are listed in ``invalid_fields``.
"""

from dataclasses import dataclass, field
from typing import Any

from app.planning import allergens
from app.planning.catalog import APPLIANCES, Catalog

DEFAULT_SERVINGS = {"adults": 2, "children": 1}
ALLERGY_STATUSES = ("known", "unknown")
BOOL_PREFERENCES = ("allow_shopping", "skip_challenge_today")


@dataclass(frozen=True)
class ProductFacts:
    """Source data for the household's current product (R6 ``load_label_context``).

    ``known``: allergens printed in the original numbers or the source flags
    (their union, plan 14:38 p.21). ``doubts``: why the data cannot be trusted
    alone (numbers missing, numbers and flags disagree, unmapped codes). Facts
    never approve a label by themselves; the parent still checks the package.
    ``cross_contact``: may-contain allergens, kept apart from what is contained.
    """

    product_id: str
    label_hash: str | None
    known: frozenset[str]
    doubts: tuple[str, ...]
    cross_contact: frozenset[str] = frozenset()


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
    invalid_fields: tuple[str, ...] = ()
    facts: dict[str, ProductFacts] = field(default_factory=dict)
    # Menu ID -> version this family confirmed under its current profile (#386).
    confirmed_menus: dict[str, int] = field(default_factory=dict)
    # Each child's age from the profile (4~8); picks the child's-portion guide band.
    child_ages: tuple[int, ...] = ()


def _label_codes(label: Any) -> frozenset[str] | None:
    """Allergen codes of a usable confirmed label, else None."""
    if not isinstance(label, dict) or label.get("status") != "confirmed":
        return None
    product = label.get("product_id")
    codes = label.get("allergens")
    if not isinstance(product, str) or not product or not isinstance(codes, list):
        return None
    if not all(isinstance(c, str) for c in codes):
        return None
    try:
        return allergens.normalize_all(codes)
    except allergens.UnknownAllergen:
        return None


def _product_facts(fact: Any) -> ProductFacts | None:
    """Parse one ``product_facts`` entry; None when its shape is wrong."""
    from app.planning.school_meal import LUNCH_ALLERGENS  # standard 1~19 numbers

    if not isinstance(fact, dict):
        return None
    product = fact.get("product_id")
    label_hash = fact.get("label_hash")
    numbers = fact.get("allergy_numbers")
    flags = fact.get("flagged_allergens", [])
    unknown = fact.get("unknown_components", [])
    contact = fact.get("cross_contact", [])
    if (
        not isinstance(product, str)
        or not product
        or (label_hash is not None and not isinstance(label_hash, str))
        or (numbers is not None and not isinstance(numbers, list))
        or not isinstance(flags, list)
        or not isinstance(unknown, list)
        or not isinstance(contact, list)
        or any(type(n) is not int for n in numbers or [])
        or any(not isinstance(f, str) for f in flags)
        or any(not isinstance(u, str) for u in unknown)
        or any(not isinstance(c, str) for c in contact)
    ):
        return None
    doubts: list[str] = []
    if label_hash is None or not label_hash.strip():
        label_hash = None
        doubts.append("facts_label_hash_missing")
    from_numbers: set[str] = set()
    if numbers is None:
        doubts.append("allergy_numbers_missing")
    else:
        for number in numbers:
            if number in LUNCH_ALLERGENS:
                from_numbers.add(LUNCH_ALLERGENS[number])
            elif "allergy_number_unmapped" not in doubts:
                doubts.append("allergy_number_unmapped")
    from_flags: set[str] = set()
    for flag in flags:
        try:
            from_flags.add(allergens.normalize(flag))
        except allergens.UnknownAllergen:
            if "flag_unmapped" not in doubts:
                doubts.append("flag_unmapped")
    if numbers is not None and from_numbers != from_flags:
        doubts.append("numbers_flags_disagree")
    if unknown:
        doubts.append("unknown_components")
    from_contact: set[str] = set()
    for code in contact:
        try:
            from_contact.add(allergens.normalize(code))
        except allergens.UnknownAllergen:
            if "cross_contact_unmapped" not in doubts:
                doubts.append("cross_contact_unmapped")
    return ProductFacts(
        product_id=product,
        label_hash=label_hash,
        known=frozenset(from_numbers | from_flags),
        doubts=tuple(doubts),
        cross_contact=frozenset(from_contact),
    )


def _str_list(raw: dict[str, Any], key: str, invalid: list[str]) -> list[str]:
    if key not in raw:
        return []
    value = raw[key]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        invalid.append(key)
        return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []
    return value


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def parse(raw: Any, catalog: Catalog) -> Conditions:
    invalid: list[str] = []
    if not isinstance(raw, dict):
        invalid.append("conditions")
        raw = {}

    avoid: set[str] = set()
    unresolved_allergies = []
    for value in _str_list(raw, "allergies", invalid):
        try:
            avoid.add(allergens.normalize(value))
        except allergens.UnknownAllergen:
            unresolved_allergies.append(value)

    excluded: set[str] = set()
    unresolved_exclusions = []
    for value in _str_list(raw, "required_exclusions", invalid):
        try:
            avoid.add(allergens.normalize(value))
            continue
        except allergens.UnknownAllergen:
            pass
        ingredient_ids = catalog.family_exclusion_ids(value)
        if ingredient_ids:
            excluded.update(ingredient_ids)
        else:
            unresolved_exclusions.append(value)

    status = raw.get("allergy_status")
    if status not in ALLERGY_STATUSES:
        status = "missing"

    preferences = raw.get("preferences")
    if preferences is None:
        preferences = {}
    elif not isinstance(preferences, dict) or any(
        k in preferences and not isinstance(preferences[k], bool) for k in BOOL_PREFERENCES
    ):
        invalid.append("preferences")
        preferences = {}
    preferences = dict(preferences)

    servings = dict(DEFAULT_SERVINGS)
    given = raw.get("servings")
    if given is not None:
        if isinstance(given, dict) and all(_is_count(given.get(k, 0)) for k in servings):
            servings.update({k: given[k] for k in servings if k in given})
        else:
            invalid.append("servings")

    codes = raw.get("appliances")
    appliances = None
    if codes is not None:
        if isinstance(codes, list) and all(isinstance(c, str) for c in codes):
            appliances = frozenset(APPLIANCES.get(c, c) for c in codes)
        else:
            invalid.append("appliances")
            appliances = frozenset()  # unknown appliances: require none to be assumed

    challenge = raw.get("challenge")
    vegetable = None
    if challenge is not None:
        if isinstance(challenge, dict) and isinstance(
            challenge.get("vegetable"), (str, type(None))
        ):
            vegetable = challenge.get("vegetable")
        else:
            invalid.append("challenge")
    if preferences.get("skip_challenge_today") or servings["children"] == 0:
        vegetable = None

    meal = raw.get("school_meal")
    if meal is not None and not isinstance(meal, dict):
        invalid.append("school_meal")
        meal = {"status": "mapping_failed"}

    labels: dict[str, frozenset[str]] = {}
    given_labels = raw.get("product_labels")
    if given_labels is not None and not isinstance(given_labels, dict):
        invalid.append("product_labels")
    elif given_labels:
        for ingredient_id, label in given_labels.items():
            label_codes = _label_codes(label)
            if label_codes is not None:
                labels[ingredient_id] = label_codes

    facts: dict[str, ProductFacts] = {}
    given_facts = raw.get("product_facts")
    if given_facts is not None and not isinstance(given_facts, dict):
        invalid.append("product_facts")
    elif given_facts:
        for ingredient_id, fact in given_facts.items():
            parsed_fact = _product_facts(fact)
            if parsed_fact is None:
                if "product_facts" not in invalid:
                    invalid.append("product_facts")
            else:
                facts[ingredient_id] = parsed_fact

    confirmed = raw.get("confirmed_menus")  # any other shape counts as no record
    # Display only (the child's-portion guide band): a bad value falls back to the
    # youngest band instead of blocking the plan like ``invalid_fields`` would.
    ages = raw.get("child_ages")
    if not (isinstance(ages, list) and all(type(a) is int and 0 <= a <= 18 for a in ages)):
        ages = None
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
        school_meal=dict(meal or {}),
        labels=labels,
        invalid_fields=tuple(invalid),
        facts=facts,
        confirmed_menus=dict(confirmed) if isinstance(confirmed, dict) else {},
        child_ages=tuple(ages or ()),
    )
