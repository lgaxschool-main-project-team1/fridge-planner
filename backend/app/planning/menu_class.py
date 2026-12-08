"""Menu facts for the list (#316): role, cuisine and how each vegetable goes in.

Facts, not judgments: nothing here filters or scores a recommendation (the role's
effect on dinner candidates waits for the #316 A/B/C decision).

- ``role``: the source dish type (식품안전나라 RCP_PAT2) decides 일품·밥 → one_dish and
  국&찌개 → soup. For its 반찬, an AI estimate asks whether a meal restaurant sells the
  recipe as a menu item (main), serves it as a side (side) or as kimchi·pickle (kimchi).
- ``cuisine``: AI estimate.
- ``vegetables``: form (whole·cut·minced·ground) and position (separate·on_top·mixed·
  main) with the source step; vegetables used only for stock and taken out are listed
  in ``stock_only_ids`` instead.

Records (``reviews/menu_class.json``) are one-model AI estimates, never a person's
review, and apply only to the exact content they read (same hash as ``ai_review``).
"""

from typing import Any

from app.planning.catalog import DATA_DIR, CatalogError

MENU_CLASS = DATA_DIR / "reviews" / "menu_class.json"
ROLES = ("one_dish", "main", "soup", "side", "kimchi", "unknown")
CUISINES = ("한식", "양식", "중식", "일식", "동남아", "퓨전", "기타")
FORMS = ("whole", "cut", "minced", "ground")
POSITIONS = ("separate", "on_top", "mixed", "main")
SOURCE_ROLES = {"일품": "one_dish", "밥": "one_dish", "국&찌개": "soup"}
PERSON_FIELDS = frozenset({"reviewed_by", "cross_checked_by"})
REQUIRED = ("combo_id", "version", "content_sha256", "method", "model", "date", "role", "cuisine")


def _problems(record: dict[str, Any], rows: set[str]) -> list[str]:
    problems = [key for key in REQUIRED if not record.get(key)]
    problems += sorted(PERSON_FIELDS & record.keys())
    if record.get("method") != "ai_estimate":
        problems.append("method")
    if record.get("role") not in ROLES:
        problems.append("role")
    if record.get("cuisine") not in CUISINES:
        problems.append("cuisine")
    for veg in record.get("vegetables", []):
        if veg.get("form") not in FORMS or veg.get("position") not in POSITIONS:
            problems.append(f"vegetable {veg.get('ingredient_id')}")
    listed = [v.get("ingredient_id") for v in record.get("vegetables", [])]
    listed += record.get("stock_only_ids", [])
    if not set(listed) <= rows:
        problems.append("unknown ingredient")
    return problems


def attach_menu_classes(
    combos: list[dict[str, Any]],
    records: list[dict[str, Any]],
    base_hashes: dict[tuple[str, int], str],
) -> None:
    """Give each menu its record as ``menu_class``. A record whose hash no longer
    matches is ignored; an incomplete one or one with a person field stops loading."""
    by_key = {(c["combo_id"], c["version"]): c for c in combos}
    for record in records:
        key = (record.get("combo_id"), record.get("version"))
        combo = by_key.get(key)
        rows = {r["ingredient_id"] for r in combo["ingredients"]} if combo else set()
        if problems := _problems(record, rows):
            raise CatalogError(f"menu_class {record.get('combo_id')}: {problems}")
        if base_hashes.get(key) != record["content_sha256"]:
            continue
        combo["menu_class"] = {
            k: record.get(k, [])
            for k in ("role", "role_evidence", "cuisine", "vegetables", "stock_only_ids")
        } | {"basis": "ai_estimate", "model": record["model"], "date": record["date"]}


def vegetable_forms(combo: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """ingredient_id → {form, position, step}; stock-only rows map to ``{"stock_only": True}``."""
    facts = combo.get("menu_class") or {}
    forms = {
        v["ingredient_id"]: {k: v[k] for k in ("form", "position", "step") if k in v}
        for v in facts.get("vegetables", [])
    }
    forms.update({iid: {"stock_only": True} for iid in facts.get("stock_only_ids", [])})
    return forms
