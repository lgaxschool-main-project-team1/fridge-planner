"""Shared fixtures for R3 tool tests (other tests do not use them)."""

import copy
import json

import pytest

from app.planning.catalog import DATA_DIR, Catalog, load_catalog

VERIFIED_EVIDENCE = {
    "cooked": True,
    "cooked_by": ["R3", "R5"],
    "cooked_on": "2026-11-20",
    "photo_keys": ["review/C001-1.jpg"],
    "checklist": {
        "split_point_works": True,
        "amounts_ok": True,
        "time_ok": True,
        "challenge_awareness_ok": True,
    },
    "notes": "test fixture",
}


@pytest.fixture(scope="session")
def seed() -> Catalog:
    """The ten team seed menus only; tests count and name them (C001~C010)."""
    return load_catalog(DATA_DIR / "combos.json", DATA_DIR / "ingredients.json")


def make_catalog(tmp_path, combos) -> Catalog:
    path = tmp_path / "combos.json"
    path.write_text(json.dumps(combos, ensure_ascii=False), "utf-8")
    return load_catalog(path, DATA_DIR / "ingredients.json")


@pytest.fixture
def verified_catalog(tmp_path, seed) -> Catalog:
    """Seed with C001 promoted to verified (as if cooked and reviewed)."""
    combos = [copy.deepcopy(c) for c in seed.combos]
    combos[0]["status"] = "verified"
    combos[0]["verification"] = dict(VERIFIED_EVIDENCE)
    combos[0]["time"]["measured"] = True
    return make_catalog(tmp_path, combos)


def stock_all(catalog: Catalog, amount: float = 1000) -> list[dict]:
    """Inventory holding every non-pantry ingredient of every combination."""
    seen: dict[tuple[str, str], dict] = {}
    for combo in catalog.combos:
        for ing in combo["ingredients"]:
            key = (ing["ingredient_id"], ing["amount"]["unit"])
            seen.setdefault(
                key,
                {
                    "ingredient_id": ing["ingredient_id"],
                    "value": amount,
                    "unit": ing["amount"]["unit"],
                    "confirmed": True,
                },
            )
    return list(seen.values())


def all_labels(catalog: Catalog) -> dict[str, dict]:
    return {
        iid: {"status": "confirmed", "product_id": f"prod-{iid}", "allergens": item["allergens"]}
        for iid, item in catalog.ingredients.items()
        if item["processed"]
    }


def base_conditions(**over) -> dict:
    cond = {
        "allergies": [],
        "allergy_status": "known",
        "required_exclusions": [],
        "preferences": {},
        "servings": {"adults": 2, "children": 1},
        "appliances": ["stove"],
        "challenge": {"vegetable": "브로콜리"},
        "school_meal": {"status": "none", "items": []},
        "product_labels": {},
    }
    cond.update(over)
    return cond
