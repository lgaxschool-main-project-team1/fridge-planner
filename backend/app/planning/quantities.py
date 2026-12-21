"""Amounts and shortage (부족량) — rules only, no unit conversion.

Domain rule (docs/02 §1-6): quantities carry value, unit and confirmation, and
count vs grams are never converted without a basis. An unknown quantity is not 0.
"""

from collections import Counter
from collections.abc import Iterable
from decimal import Decimal
from math import isfinite
from typing import Any

from app.planning.catalog import PANTRY, Catalog
from app.planning.measures import kitchen_amounts

QUALITATIVE_UNITS = frozenset({"약간", "적당량"})


# A child eats about half an adult portion (seed menus: child rows are 0.5–0.6 of adult).
# shortcut: one ratio for every menu (PM #261: initial cooking estimate); revisit once cooked.
CHILD_PORTION = 0.5


def amount_range(
    amount: dict[str, Any], servings: dict[str, int], recipe_servings: int | None = None
) -> tuple[float, float]:
    """Per-person ranges are multiplied by headcount; ``fixed`` is per batch.

    A menu with ``recipe_servings`` (servings its source amounts make, from the data
    review) scales its batch to this household's headcount.
    """
    if "fixed" in amount:
        lo, hi = amount["fixed"]["min"], amount["fixed"]["max"]
        if recipe_servings:
            people = servings["adults"] + servings["children"] * CHILD_PORTION
            factor = people / recipe_servings
            return lo * factor, hi * factor
        return lo, hi
    lo = hi = 0.0
    for who, count in (("adult", servings["adults"]), ("child", servings["children"])):
        if who in amount:
            lo += amount[who]["min"] * count
            hi += amount[who]["max"] * count
    return lo, hi


def merge_amounts(
    rows: list[dict[str, Any]],
    servings: dict[str, int],
    recipe_servings: int | None = None,
    *,
    combo: dict | None = None,
) -> list[dict[str, Any]]:
    """Sum active ingredient rows by (ingredient_id, unit) for display and shortage."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["ingredient_id"], row["amount"]["unit"])
        qualitative = key[1] in QUALITATIVE_UNITS
        out = merged.setdefault(
            key,
            {
                "ingredient_id": row["ingredient_id"],
                "name": row["name"],
                "roles": [],
                "unit": row["amount"]["unit"],
                "min": None if qualitative else 0.0,
                "max": None if qualitative else 0.0,
                "optional": True,
            },
        )
        out["roles"].append(row["role"])
        if not qualitative:
            lo, hi = amount_range(row["amount"], servings, recipe_servings)
            out["min"] = round(out["min"] + lo, 2)
            out["max"] = round(out["max"] + hi, 2)
        out["optional"] = out["optional"] and bool(row.get("optional"))
        if row.get("amount_basis"):
            out["estimated"] = True  # #517: public-recipe estimate, never an exact stock use
        if recipe_servings and not qualitative:
            # PM (#261): shown as "가족 인원 기준 예상 분량", never as a nutrition target.
            out["amount_basis"] = "household_estimate"
    if combo and recipe_servings:
        kitchen_amounts(
            merged.values(),
            combo,
            (servings["adults"] + servings["children"] * CHILD_PORTION) / recipe_servings,
        )
    return list(merged.values())


def combine_dinner_ingredients(
    ingredients: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Combine checked recipes for an approval with one shopping row per ingredient."""
    rows: dict[str, dict[str, Any]] = {}
    conflicting_ids: list[str] = []
    for row in ingredients:
        ingredient_id = row["ingredient_id"]
        previous = rows.get(ingredient_id)
        if previous is None:
            rows[ingredient_id] = dict(row)
            continue
        if row.get("estimated"):  # one estimated part makes the sum an estimate (#517)
            previous["estimated"] = True
        if previous["unit"] != row["unit"]:
            units = {previous["unit"], row["unit"]}
            if units & QUALITATIVE_UNITS:
                # A measured portion plus an unspecified amount is never an exact deduction.
                previous.update(
                    unit="적당량",
                    need_min=None,
                    need_max=None,
                    to_buy=previous["to_buy"] or row["to_buy"],
                )
                continue
            if units == {"큰술", "작은술"} or (units == {"g", "ml"} and row.get("name") == "물"):
                row = dict(row)
                for item in (previous, row):
                    if item["unit"] == "큰술":
                        for key in ("need_min", "need_max"):
                            if item[key] is not None:
                                item[key] *= 3
                    item["unit"] = "작은술" if "작은술" in units else "ml"
            elif ingredient_id not in conflicting_ids:
                conflicting_ids.append(ingredient_id)
            if previous["unit"] != row["unit"]:
                continue
        for key in ("need_min", "need_max"):
            first, second = previous[key], row[key]
            previous[key] = None if first is None or second is None else round(first + second, 2)
        previous["to_buy"] = previous["to_buy"] or row["to_buy"]
    return list(rows.values()), conflicting_ids


def _stock_unit(unit: str) -> str:
    # One animal or egg is a single counted item, unlike packs, slices or cloves.
    return "개" if unit in ("마리", "알") else unit


def exact_recipe_stock_amounts(
    rows: list[dict[str, Any]],
) -> dict[str, tuple[Decimal, str]]:
    """Use only one explicit quantity in the same unit as the stock ledger."""
    counts = Counter(row.get("ingredient_id") for row in rows)
    amounts = {}
    for row in rows:
        ingredient_id, unit = row.get("ingredient_id"), row.get("unit")
        lo, hi = row.get("need_min"), row.get("need_max")
        unit = _stock_unit(unit)
        if (
            not ingredient_id
            or counts[ingredient_id] != 1
            or row.get("to_buy")
            or row.get("estimated")
            or unit not in {"g", "개"}
            or type(lo) not in (int, float)
            or not isfinite(lo)
            or not 0 < lo <= 9_999_999_999
            or lo != hi
        ):
            continue
        value = Decimal(str(lo))
        if (unit == "개" and value != value.to_integral_value()) or value != value.quantize(
            Decimal("0.01")
        ):
            continue
        amounts[ingredient_id] = (value, unit)
    return amounts


def stock_index(inventory: list[dict[str, Any]], catalog: Catalog) -> dict[str, dict[str, Any]]:
    """ingredient_id → {"confirmed": {unit: summed value}, "unconfirmed": bool}."""
    out: dict[str, dict[str, Any]] = {}
    for item in inventory or []:
        if not isinstance(item, dict):
            continue
        ingredient_id = item.get("ingredient_id") or catalog.id_for_name(item.get("name"))
        if not ingredient_id:
            continue
        entry = out.setdefault(ingredient_id, {"confirmed": {}, "unconfirmed": False})
        value = item.get("value", item.get("quantity"))
        unit = item.get("unit")
        valid = type(value) is int or (type(value) is float and isfinite(value))
        if item.get("confirmed") is True and valid and value >= 0 and unit:
            unit = _stock_unit(unit)
            entry["confirmed"][unit] = entry["confirmed"].get(unit, 0) + value
        else:
            entry["unconfirmed"] = True
    return out


def shortage(
    ingredients: list[dict[str, Any]], inventory: list[dict[str, Any]], catalog: Catalog
) -> dict[str, Any]:
    """Status per merged row: enough | short | missing | quantity_unknown |
    pantry_assumed | optional_missing. short_by = max(0, need_min − confirmed)."""
    stock = stock_index(inventory, catalog)
    rows = []
    for ing in ingredients:
        row = {k: ing[k] for k in ("ingredient_id", "name", "unit")}
        row.update(need_min=ing["min"], need_max=ing["max"], have=None, short_by=None)
        entry = stock.get(ing["ingredient_id"])
        if entry is None:
            if ing["ingredient_id"] in PANTRY:
                row["status"] = "pantry_assumed"
            else:
                row["status"] = "optional_missing" if ing.get("optional") else "missing"
        elif ing["min"] is not None and _stock_unit(ing["unit"]) in entry["confirmed"]:
            have = entry["confirmed"][_stock_unit(ing["unit"])]
            row["have"] = have
            row["short_by"] = round(max(0.0, ing["min"] - have), 2)
            row["status"] = "short" if row["short_by"] > 0 else "enough"
            if row["status"] == "short" and ing.get("optional"):
                row["status"] = "optional_missing"
        else:
            row["status"] = "optional_missing" if ing.get("optional") else "quantity_unknown"
        rows.append(row)
    to_buy = sorted({r["ingredient_id"] for r in rows if r["status"] in ("missing", "short")})
    return {"items": rows, "to_buy": to_buy}
