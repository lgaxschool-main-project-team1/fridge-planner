"""Allergen codes: MFDS 19 labelling items stored as 22 internal codes.

조개류(shellfish) is the parent of 굴·전복·홍합. Avoiding the parent blocks every
child. Avoiding one child also blocks an ingredient labelled only as generic
shellfish, because its species is unknown (conservative, needs a label to clear).
"""

from collections.abc import Iterable

ALLERGENS: dict[str, str] = {
    "egg": "알류",
    "milk": "우유",
    "buckwheat": "메밀",
    "peanut": "땅콩",
    "soybean": "대두",
    "wheat": "밀",
    "mackerel": "고등어",
    "crab": "게",
    "shrimp": "새우",
    "pork": "돼지고기",
    "peach": "복숭아",
    "tomato": "토마토",
    "sulfites": "아황산류",
    "walnut": "호두",
    "chicken": "닭고기",
    "beef": "쇠고기",
    "squid": "오징어",
    "shellfish": "조개류",
    "oyster": "굴",
    "abalone": "전복",
    "mussel": "홍합",
    "pine_nut": "잣",
}

PARENT: dict[str, str] = {"oyster": "shellfish", "abalone": "shellfish", "mussel": "shellfish"}

_ALIASES: dict[str, str] = {
    **{ko: code for code, ko in ALLERGENS.items()},
    "난류": "egg",
    "달걀": "egg",
    "계란": "egg",
    "소고기": "beef",
}


class UnknownAllergen(ValueError):
    pass


def normalize(value: str) -> str:
    """Return the internal code for a code, Korean label or known alias."""
    if value in ALLERGENS:
        return value
    try:
        return _ALIASES[value]
    except KeyError as exc:
        raise UnknownAllergen(value) from exc


def codes_named_in(text: str) -> frozenset[str]:
    """Codes whose Korean name or alias appears inside free text (conservative).

    "콩" counts as soybean, so 완두콩 is held for a soybean-allergic family.
    """
    names = {**_ALIASES, "콩": "soybean"}
    return frozenset(code for name, code in names.items() if name in text)


def normalize_all(values: Iterable[str]) -> frozenset[str]:
    return frozenset(normalize(v) for v in values)


def expand_avoid(codes: Iterable[str]) -> frozenset[str]:
    """Codes that must be blocked for a set of avoided codes."""
    out = set(codes)
    for child, parent in PARENT.items():
        if parent in out:
            out.add(child)
    return frozenset(out)


def hits(contained: Iterable[str], avoid: Iterable[str]) -> frozenset[str]:
    """Avoided codes matched by an ingredient's contained codes."""
    contained = frozenset(contained)
    avoided = frozenset(avoid)
    blocked = expand_avoid(avoided)
    found = set(contained & blocked)
    # A generic shellfish ingredient may be any species: block it for any child avoid.
    if "shellfish" in contained:
        found |= {c for c in avoided if PARENT.get(c) == "shellfish"}
    return frozenset(found)
