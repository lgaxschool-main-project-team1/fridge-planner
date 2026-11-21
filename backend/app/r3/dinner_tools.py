"""R3 part of ``DinnerPlanTools`` (backend/app/graphs/dinner_plan.py).

Implements: search_allowed_combinations, suggest_condition_changes,
apply_condition_change, compose_plan, validate_plan. Photo/vision methods
(load_context, check_photo_quality, recognize_fridge) belong to R1/R6.

Conditions keys read here (see docs/contracts/r3_tools.md):
  allergies, required_exclusions, allergy_unknown, preferences,
  servings {adults, children}, appliances [codes], challenge {vegetable},
  school_meal {status, items[{main_category, cooking_type}]},
  product_labels {ingredient_id: {status, allergens}}
"""

import copy
from typing import Any

from app.r3 import allergens, rules
from app.r3.catalog import APPLIANCES, Catalog, load_catalog
from app.r3.quantities import index_inventory, plan_ingredients, shortage

PLAN_SCHEMA = "r3.plan.v1"
DEFAULT_SERVINGS = {"adults": 2, "children": 1}
MAX_SHOPPING_ITEMS = 2
LONG_STORED_DAYS = 5

PREFERENCE_OPTIONS: dict[str, dict[str, Any]] = {
    "allow_shopping": {
        "change": {"allow_shopping": True},
        "description": f"재료를 최대 {MAX_SHOPPING_ITEMS}개 사면 만들 수 있는 조합이 있어요",
    },
    "skip_challenge_today": {
        "change": {"skip_challenge_today": True},
        "description": "오늘은 도전 한 입을 쉬면 만들 수 있는 조합이 있어요",
    },
    "allow_shopping_and_skip_challenge": {
        "change": {"allow_shopping": True, "skip_challenge_today": True},
        "description": "재료를 사고 오늘 도전 한 입을 쉬면 만들 수 있는 조합이 있어요",
    },
}


def _prefs(conditions: dict[str, Any]) -> dict[str, Any]:
    return conditions.get("preferences") or {}


def _servings(conditions: dict[str, Any]) -> dict[str, int]:
    return {**DEFAULT_SERVINGS, **(conditions.get("servings") or {})}


def _challenge_vegetable(conditions: dict[str, Any]) -> str | None:
    if _prefs(conditions).get("skip_challenge_today") or _servings(conditions)["children"] == 0:
        return None
    challenge = conditions.get("challenge") or {}
    return challenge.get("vegetable")


class R3DinnerTools:
    def __init__(self, catalog: Catalog | None = None, statuses: tuple[str, ...] = ("verified",)):
        self.catalog = catalog or load_catalog()
        self.statuses = statuses

    # -- helpers ---------------------------------------------------------------

    def _appliances_ok(self, combo: dict[str, Any], conditions: dict[str, Any]) -> bool:
        codes = conditions.get("appliances")
        if codes is None:  # unknown: do not filter, the guardian sees the requirement
            return True
        have = {APPLIANCES.get(c, c) for c in codes}
        need = combo["appliances"]
        if not set(need.get("required", [])) <= have:
            return False
        return all(have & set(group) for group in need.get("required_any_of", []))

    def _omitted(
        self, combo: dict[str, Any], conditions: dict[str, Any], stock: dict[str, dict]
    ) -> tuple[set[str], bool]:
        """Optional ingredients left out, and whether a required one is blocked."""
        avoid = rules.avoid_codes(conditions)
        excluded = rules.excluded_ingredient_ids(conditions)
        omitted: set[str] = set()
        blocked = False
        for ing in combo["ingredients"]:
            iid = ing["ingredient_id"]
            unsafe = iid in excluded or bool(
                allergens.hits(rules.ingredient_codes(self.catalog, conditions, ing), avoid)
            )
            if ing["role"] == "challenge":
                if unsafe:
                    omitted.add(iid)
                continue
            if ing.get("optional"):
                if unsafe or iid not in stock:
                    omitted.add(iid)
            elif unsafe:
                if ing["role"] == "child_finish" and _servings(conditions)["children"] == 0:
                    continue
                blocked = True
        return omitted, blocked

    def _evaluate(
        self, combo: dict[str, Any], conditions: dict[str, Any], inventory: list[dict]
    ) -> dict[str, Any] | None:
        """Return a candidate summary, or None when the combination is not allowed."""
        if not self._appliances_ok(combo, conditions):
            return None
        if rules.meal_overlaps(conditions, combo["main_category"], combo["cooking_type"]):
            return None
        stock = index_inventory(inventory, self.catalog)
        omitted, blocked = self._omitted(combo, conditions, stock)
        if blocked:
            return None
        vegetable = _challenge_vegetable(conditions)
        if vegetable is not None:
            option_ids = {
                i["ingredient_id"]
                for i in combo["ingredients"]
                if i["role"] == "challenge" and i["name"] == vegetable
            }
            if not option_ids or option_ids <= omitted:
                return None
        servings = _servings(conditions)
        ingredients = plan_ingredients(combo, servings, vegetable, omitted)
        short = shortage(ingredients, inventory, self.catalog)
        limit = MAX_SHOPPING_ITEMS if _prefs(conditions).get("allow_shopping") else 0
        if len(short["to_buy"]) > limit:
            return None
        long_stored = sum(
            1
            for ing in ingredients
            if (stock.get(ing["ingredient_id"]) or {}).get("stored_days", 0) >= LONG_STORED_DAYS
        )
        return {
            "id": combo["combo_id"],
            "version": combo["version"],
            "name": combo["name"],
            "status": combo["status"],
            "main_category": combo["main_category"],
            "cooking_type": combo["cooking_type"],
            "challenge_vegetable": vegetable,
            "omitted_optional": sorted(omitted),
            "to_buy": short["to_buy"],
            "long_stored_used": long_stored,
        }

    def _search(self, conditions: dict[str, Any], inventory: list[dict]) -> list[dict[str, Any]]:
        found = []
        for combo in self.catalog.published(self.statuses):
            summary = self._evaluate(combo, conditions, inventory)
            if summary is not None:
                found.append(summary)
        # Rank: fewer purchases → more long-stored ingredients used → id (stable).
        found.sort(key=lambda s: (len(s["to_buy"]), -s["long_stored_used"], s["id"]))
        return found

    # -- DinnerPlanTools (R3) ----------------------------------------------------

    def search_allowed_combinations(
        self, conditions: dict[str, Any], inventory: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        return self._search(conditions, inventory)

    def suggest_condition_changes(
        self, conditions: dict[str, Any], inventory: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Only changeable preferences that would actually produce a combination."""
        options = []
        prefs = _prefs(conditions)
        for option_id, spec in PREFERENCE_OPTIONS.items():
            if all(prefs.get(k) == v for k, v in spec["change"].items()):
                continue  # already applied
            trial = copy.deepcopy(conditions)
            trial["preferences"] = {**prefs, **spec["change"]}
            count = len(self._search(trial, inventory))
            if count:
                options.append(
                    {
                        "id": option_id,
                        "condition_type": "preference",
                        "description": spec["description"],
                        "change": dict(spec["change"]),
                        "combination_count": count,
                    }
                )
        # Offer the combined option only when no single change helps.
        if any(o["id"] != "allow_shopping_and_skip_challenge" for o in options):
            options = [o for o in options if o["id"] != "allow_shopping_and_skip_challenge"]
        return options

    def apply_condition_change(
        self, conditions: dict[str, Any], option: dict[str, Any]
    ) -> dict[str, Any]:
        spec = PREFERENCE_OPTIONS.get(option.get("id"))
        if option.get("condition_type") != "preference" or spec is None:
            raise ValueError(f"not a changeable preference: {option.get('id')}")
        updated = copy.deepcopy(conditions)
        updated["preferences"] = {**_prefs(conditions), **spec["change"]}
        return updated

    def compose_plan(
        self,
        combinations: list[dict[str, Any]],
        conditions: dict[str, Any],
        inventory: list[dict[str, Any]],
        feedback: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Build the plan from reviewed text only; skip combinations rejected before."""
        if not combinations:
            raise ValueError("compose_plan needs at least one allowed combination")
        rejected = {
            (entry.get("target") or {}).get("combination_id")
            for entry in (feedback or {}).get("issues", [])
        }
        chosen = next((c for c in combinations if c["id"] not in rejected), combinations[0])
        combo = self.catalog.get(chosen["id"], chosen["version"])
        if combo is None:
            raise ValueError(f"unknown combination {chosen['id']} v{chosen['version']}")

        servings = _servings(conditions)
        vegetable = chosen["challenge_vegetable"]
        omitted = set(chosen["omitted_optional"])
        ingredients = plan_ingredients(combo, servings, vegetable, omitted)

        steps = [
            {
                "step_id": f"common-{s['no']}",
                "phase": "common",
                "text": s["text"],
                "minutes": s.get("minutes"),
                "appliance": s.get("appliance"),
            }
            for s in combo["common_steps"]
        ]
        steps.append(
            {
                "step_id": "split",
                "phase": "split",
                "text": combo["split"]["instruction"],
                "minutes": None,
                "appliance": None,
                "after_step": combo["split"]["after_step"],
            }
        )
        for who in ("adult", "child"):
            if who == "child" and servings["children"] == 0:
                continue
            if who == "adult" and servings["adults"] == 0:
                continue
            steps += [
                {
                    "step_id": f"{who}-{s['no']}",
                    "phase": f"{who}_finish",
                    "text": s["text"],
                    "minutes": s.get("minutes"),
                    "appliance": s.get("appliance"),
                }
                for s in combo["finishes"][who]
            ]

        challenge = None
        if vegetable:
            challenge = next(
                copy.deepcopy(o)
                for o in combo["challenge_slot"]["options"]
                if o["vegetable"] == vegetable
            )
        names = {i["ingredient_id"]: i["name"] for i in combo["ingredients"]}
        return {
            "schema": PLAN_SCHEMA,
            "combination_id": combo["combo_id"],
            "combination_version": combo["version"],
            "review_status": combo["status"],
            "name": combo["name"],
            "servings": servings,
            "steps": steps,
            "split_reason": combo["split"]["reason"],
            "challenge": challenge,
            "ingredients": ingredients,
            "omitted": [{"ingredient_id": i, "name": names.get(i, i)} for i in sorted(omitted)],
            "shortage": shortage(ingredients, inventory, self.catalog),
            "time": combo["time"],
            "safety_notes": combo.get("safety_notes", []),
        }

    def validate_plan(self, plan: dict[str, Any], conditions: dict[str, Any]) -> dict[str, Any]:
        return rules.validate(plan, conditions, self.catalog)
