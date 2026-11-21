"""Reviewed combinations (검수 조합) and the ingredient master.

The JSON files under ``data/`` are the R3 seed until R6 loads them into MySQL.
Only combinations whose status is in ``statuses`` are searchable; production uses
``("verified",)``. A combination is published per (combo_id, highest version).
"""

import copy
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.r3 import allergens

DATA_DIR = Path(__file__).parent / "data"

# Seasonings a photo cannot track. They are assumed on hand but still need a
# confirmed product label when processed.
PANTRY = frozenset(
    {
        "water",
        "salt",
        "sugar",
        "pepper",
        "oil",
        "sesame_oil",
        "soy_sauce",
        "soup_soy_sauce",
        "gochujang",
        "gochugaru",
        "garlic",
    }
)

# Appliance codes accepted from conditions, mapped to the names in the seed.
APPLIANCES: dict[str, str] = {
    "stove": "가스레인지_인덕션",
    "oven": "오븐",
    "air_fryer": "에어프라이어",
    "microwave": "전자레인지",
    "rice_cooker": "전기밥솥",
}


@dataclass(frozen=True)
class Catalog:
    combos: tuple[dict[str, Any], ...]
    ingredients: dict[str, dict[str, Any]]

    def get(self, combo_id: str, version: int) -> dict[str, Any] | None:
        for combo in self.combos:
            if combo["combo_id"] == combo_id and combo["version"] == version:
                return copy.deepcopy(combo)
        return None

    def published(self, statuses: Iterable[str]) -> list[dict[str, Any]]:
        allowed = set(statuses)
        latest: dict[str, dict[str, Any]] = {}
        for combo in self.combos:
            if combo["status"] not in allowed:
                continue
            current = latest.get(combo["combo_id"])
            if current is None or combo["version"] > current["version"]:
                latest[combo["combo_id"]] = combo
        return [copy.deepcopy(latest[k]) for k in sorted(latest)]

    def ingredient_allergens(self, ingredient_id: str) -> frozenset[str]:
        item = self.ingredients.get(ingredient_id)
        return allergens.normalize_all(item["allergens"]) if item else frozenset()

    def is_processed(self, ingredient_id: str) -> bool:
        item = self.ingredients.get(ingredient_id)
        # Unknown ingredient: treat as processed so its label must be confirmed.
        return True if item is None else bool(item["processed"])

    def id_for_name(self, name: str) -> str | None:
        for ingredient_id, item in self.ingredients.items():
            if item["name"] == name or ingredient_id == name:
                return ingredient_id
        return None


def load_catalog(combos_path: Path | None = None, ingredients_path: Path | None = None) -> Catalog:
    combos = json.loads((combos_path or DATA_DIR / "combos.json").read_text("utf-8"))
    master = json.loads((ingredients_path or DATA_DIR / "ingredients.json").read_text("utf-8"))
    return Catalog(
        combos=tuple(combos),
        ingredients={item["ingredient_id"]: item for item in master},
    )
