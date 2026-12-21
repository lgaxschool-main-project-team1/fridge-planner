"""Map ingredient names read from a fridge photo to catalog ingredient IDs.

Rules from #352 (R5, 2026-12-10): exact match after the same normalization as
the stock search API (NFKC, case-folded, spaces removed). No LLM, similarity or
partial match decides an ID.

The seed dictionary is searched first. A name it does not have is looked up in
``extra`` (the imported ingredients the stock API also accepts), so a plainly
read name such as "마늘" or "닭고기" is offered as read instead of being dropped.
Seed first keeps names that exist in both from becoming ``multiple`` (#375).
Nothing is stored until the parent confirms the row in the app.

- One ID matches: a recognized row the parent still has to confirm.
- Several IDs match: no automatic pick. The row goes to ``unmatched`` with all
  matching IDs as ``suggestions`` and ``reason: "multiple"``; the parent picks.
- No ID matches: ``unmatched`` with ``reason: "not_in_dictionary"``. Up to three
  name suggestions are shown for the parent to pick from; they are never applied
  on their own.

R3's reviewed aliases (#352) can feed ``names`` later without changing the shape.
"""

from collections.abc import Iterable, Mapping
from typing import Any
from unicodedata import normalize

from app.planning.catalog import same_food

MAX_SUGGESTIONS = 3


def name_key(name: str) -> str:
    return "".join(normalize("NFKC", name).casefold().split())


def _index(names: Mapping[str, str]) -> dict[str, list[str]]:
    """Normalized name -> every ingredient ID with that name (sorted)."""
    index: dict[str, list[str]] = {}
    for ingredient_id in sorted(names):
        index.setdefault(name_key(names[ingredient_id]), []).append(ingredient_id)
    return index


def _row(ingredient_id: str, names: Mapping[str, str]) -> dict[str, str]:
    return {"ingredient_id": ingredient_id, "name": names[ingredient_id]}


def _suggestions(key: str, names: Mapping[str, str], index: dict[str, list[str]]) -> list[dict]:
    """Names that contain the reading or are contained in it, for the parent to pick."""
    found: dict[str, dict] = {}
    for other_key, ids in sorted(index.items(), key=lambda item: (len(item[0]), item[0])):
        if other_key != key and (key in other_key or (len(other_key) >= 2 and other_key in key)):
            for ingredient_id in ids:
                found.setdefault(ingredient_id, _row(ingredient_id, names))
        if len(found) >= MAX_SUGGESTIONS:
            break
    return list(found.values())[:MAX_SUGGESTIONS]


def map_scanned_items(
    items: Iterable[Mapping[str, Any]],
    names: Mapping[str, str],
    extra: Mapping[str, str] | None = None,
) -> dict[str, list[dict]]:
    """``items``: ``[{"name", "status"}]`` from Vision. ``names``: seed ``{id: name}``.
    ``extra``: other ``{id: name}`` the stock API accepts, used only when the seed has
    no exact match. IDs already in ``names`` are ignored there.

    Returns ``{"recognized": [{ingredient_id, name, seen_as, status}],
    "unmatched": [{name, status, reason, suggestions: [{ingredient_id, name}]}]}``.
    One row per ingredient ID or reading; a ``confirmed`` reading wins over ``uncertain``.
    """
    index = _index(names)
    extra_names = {i: n for i, n in (extra or {}).items() if i not in names}
    extra_index = _index(extra_names)
    all_names = {**extra_names, **names}
    recognized: dict[str, dict] = {}
    unmatched: dict[str, dict] = {}
    for item in items:
        seen_as, status = item["name"], item["status"]
        key = name_key(seen_as)
        ids = index.get(key) or extra_index.get(key, [])
        if len(ids) > 1 and len({same_food(i) for i in ids}) == 1:
            ids = ids[:1]  # spacing-only twins (닭 가슴살·닭가슴살) are one food, not a choice
        if len(ids) != 1:
            previous = unmatched.get(key)
            if previous is None:
                unmatched[key] = {
                    "name": seen_as,
                    "status": status,
                    "reason": "multiple" if ids else "not_in_dictionary",
                    "suggestions": (
                        [_row(ingredient_id, all_names) for ingredient_id in ids]
                        if ids
                        else _suggestions(key, names, index)
                        or _suggestions(key, extra_names, extra_index)
                    ),
                }
            elif previous["status"] == "uncertain" and status == "confirmed":
                previous["status"] = status
            continue
        (ingredient_id,) = ids
        previous = recognized.get(ingredient_id)
        if previous is None or (previous["status"] == "uncertain" and status == "confirmed"):
            recognized[ingredient_id] = {
                **_row(ingredient_id, all_names),
                "seen_as": seen_as,
                "status": status,
            }
    return {"recognized": list(recognized.values()), "unmatched": list(unmatched.values())}
