"""Amounts and shortage (부족량) — rules only, no unit conversion.

Domain rule (docs/02 §1-6): quantities carry value, unit and confirmation, and
count vs grams are never converted without a basis. An unknown quantity is not 0.
"""

from typing import Any

from app.r3.catalog import PANTRY, Catalog


def _range(amount: dict[str, Any], adults: int, children: int) -> tuple[float, float]:
    if "fixed" in amount:  # per batch
        return amount["fixed"]["min"], amount["fixed"]["max"]
    lo = hi = 0.0
    if "adult" in amount:
        lo += amount["adult"]["min"] * adults
        hi += amount["adult"]["max"] * adults
    if "child" in amount:
        lo += amount["child"]["min"] * children
        hi += amount["child"]["max"] * children
    return lo, hi


def plan_ingredients(
    combo: dict[str, Any],
    servings: dict[str, int],
    challenge_vegetable: str | None,
    omitted: set[str],
) -> list[dict[str, Any]]:
    """Ingredients used by this plan with summed amount ranges (same id + unit)."""
    adults, children = servings["adults"], servings["children"]
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for ing in combo["ingredients"]:
        if ing["ingredient_id"] in omitted:
            continue
        if ing["role"] == "challenge" and ing["name"] != challenge_vegetable:
            continue
        if ing["role"] == "child_finish" and children == 0:
            continue
        lo, hi = _range(ing["amount"], adults, children)
        key = (ing["ingredient_id"], ing["amount"]["unit"])
        row = merged.setdefault(
            key,
            {
                "ingredient_id": ing["ingredient_id"],
                "name": ing["name"],
                "roles": [],
                "unit": ing["amount"]["unit"],
                "min": 0.0,
                "max": 0.0,
                "processed": ing["processed"],
            },
        )
        row["roles"].append(ing["role"])
        row["min"] += lo
        row["max"] += hi
    return [
        {**row, "min": round(row["min"], 2), "max": round(row["max"], 2)} for row in merged.values()
    ]


def index_inventory(inventory: list[dict[str, Any]], catalog: Catalog) -> dict[str, dict]:
    """Map ingredient_id → inventory item. Items without a known id are skipped."""
    out: dict[str, dict] = {}
    for item in inventory:
        ingredient_id = item.get("ingredient_id") or catalog.id_for_name(item.get("name", ""))
        if ingredient_id:
            out[ingredient_id] = item
    return out


def shortage(
    ingredients: list[dict[str, Any]], inventory: list[dict[str, Any]], catalog: Catalog
) -> dict[str, Any]:
    """Per-ingredient status: enough | short | missing | quantity_unknown | pantry_assumed.

    short_by = max(0, need_min − confirmed quantity) when the unit matches.
    """
    stock = index_inventory(inventory, catalog)
    rows = []
    for ing in ingredients:
        row = {k: ing[k] for k in ("ingredient_id", "name", "unit")}
        row.update(need_min=ing["min"], need_max=ing["max"], have=None, short_by=None)
        item = stock.get(ing["ingredient_id"])
        if item is None:
            row["status"] = "pantry_assumed" if ing["ingredient_id"] in PANTRY else "missing"
        else:
            value = item.get("value", item.get("quantity"))
            if value is None or not item.get("confirmed", False) or item.get("unit") != ing["unit"]:
                row["status"] = "quantity_unknown"
            else:
                row["have"] = value
                gap = round(max(0.0, ing["min"] - value), 2)
                row["short_by"] = gap
                row["status"] = "short" if gap > 0 else "enough"
        rows.append(row)
    to_buy = [r["ingredient_id"] for r in rows if r["status"] in ("missing", "short")]
    return {"items": rows, "to_buy": to_buy}
