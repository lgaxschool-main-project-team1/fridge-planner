"""Map ingredient names read from a fridge photo to catalog ingredient IDs.

Exact match only, after the same normalization as the stock search API
(NFKC, case-folded, spaces removed). Names without an exact match are shown to
the parent with up to three catalog suggestions; nothing is mapped silently.
R3's alias rules (#352) can replace ``_candidates`` later without changing the
result shape.
"""

from collections.abc import Iterable, Mapping
from typing import Any
from unicodedata import normalize

MAX_SUGGESTIONS = 3


def name_key(name: str) -> str:
    return "".join(normalize("NFKC", name).casefold().split())


def _index(names: Mapping[str, str], preferred: frozenset[str]) -> dict[str, str]:
    """Normalized name -> one ingredient ID. Duplicate spellings (e.g. "다진파" and
    "다진 파") resolve to the seed catalog ID first, then the shortest ID."""
    index: dict[str, str] = {}
    for ingredient_id, name in sorted(
        names.items(), key=lambda item: (item[0] not in preferred, len(item[0]), item[0])
    ):
        index.setdefault(name_key(name), ingredient_id)
    return index


def _suggestions(key: str, names: Mapping[str, str], index: dict[str, str]) -> list[dict]:
    if len(key) < 1:
        return []
    found: dict[str, dict] = {}
    for other_key, ingredient_id in sorted(index.items(), key=lambda item: (len(item[0]), item[0])):
        if other_key != key and (key in other_key or (len(other_key) >= 2 and other_key in key)):
            found.setdefault(
                ingredient_id, {"ingredient_id": ingredient_id, "name": names[ingredient_id]}
            )
        if len(found) == MAX_SUGGESTIONS:
            break
    return list(found.values())


def map_scanned_items(
    items: Iterable[Mapping[str, Any]],
    names: Mapping[str, str],
    *,
    preferred_ids: Iterable[str] = (),
) -> dict[str, list[dict]]:
    """``items``: ``[{"name", "status"}]`` from Vision. Returns

    ``{"recognized": [{ingredient_id, name, seen_as, status}],
       "unmatched": [{name, status, suggestions: [{ingredient_id, name}]}]}``

    One row per ingredient ID; a ``confirmed`` reading wins over ``uncertain``.
    """
    index = _index(names, frozenset(preferred_ids))
    recognized: dict[str, dict] = {}
    unmatched: dict[str, dict] = {}
    for item in items:
        seen_as, status = item["name"], item["status"]
        key = name_key(seen_as)
        ingredient_id = index.get(key)
        if ingredient_id is None:
            if key not in unmatched:
                unmatched[key] = {
                    "name": seen_as,
                    "status": status,
                    "suggestions": _suggestions(key, names, index),
                }
            continue
        previous = recognized.get(ingredient_id)
        if previous is None or (previous["status"] == "uncertain" and status == "confirmed"):
            recognized[ingredient_id] = {
                "ingredient_id": ingredient_id,
                "name": names[ingredient_id],
                "seen_as": seen_as,
                "status": status,
            }
    return {"recognized": list(recognized.values()), "unmatched": list(unmatched.values())}
