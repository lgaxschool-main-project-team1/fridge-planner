"""R3 part of ``DinnerPlanTools`` (backend/app/graphs/dinner_plan.py).

Implements: search_allowed_combinations, suggest_condition_changes,
apply_condition_change, compose_plan, validate_plan. Photo/vision methods
(load_context, check_photo_quality, recognize_fridge) belong to R1/R6.
Condition keys are documented in docs/contracts/r3_tools.md and parsed once in
conditions.py.
"""

import copy
from typing import Any

from app.r3 import rules
from app.r3.catalog import Catalog, load_catalog
from app.r3.conditions import parse
from app.r3.planner import active_rows, build_core
from app.r3.quantities import merge_amounts, shortage

MAX_SHOPPING_ITEMS = rules.MAX_SHOPPING_ITEMS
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


class R3DinnerTools:
    def __init__(self, catalog: Catalog | None = None, statuses: tuple[str, ...] = ("verified",)):
        self.catalog = catalog or load_catalog()
        self.statuses = statuses

    def _search(self, conditions: dict[str, Any], inventory: list[dict]) -> list[dict[str, Any]]:
        cond = parse(conditions or {}, self.catalog)
        limit = MAX_SHOPPING_ITEMS if cond.preferences.get("allow_shopping") else 0
        stored: dict[str, int] = {}
        for item in inventory or []:
            if isinstance(item, dict):
                iid = item.get("ingredient_id") or self.catalog.id_for_name(item.get("name"))
                if iid:
                    stored[iid] = max(stored.get(iid, 0), item.get("stored_days") or 0)
        found = []
        for combo in self.catalog.published(self.statuses):
            issues, confirm = rules.check_combo(combo, cond, self.catalog)
            if issues:
                continue
            rows = active_rows(combo, cond)
            short = shortage(merge_amounts(rows, cond.servings), inventory, self.catalog)
            if len(short["to_buy"]) > limit:
                continue
            _, inventory_confirm = rules.check_inventory(short, cond)
            confirm.extend(inventory_confirm)
            used = {r["ingredient_id"] for r in rows}
            long_stored = sum(1 for iid in used if stored.get(iid, 0) >= LONG_STORED_DAYS)
            found.append(
                {
                    "id": combo["combo_id"],
                    "version": combo["version"],
                    "name": combo["name"],
                    "status": combo["status"],
                    "main_category": combo["main_category"],
                    "cooking_type": combo["cooking_type"],
                    "challenge_vegetable": cond.challenge_vegetable,
                    "to_buy": short["to_buy"],
                    "long_stored_used": long_stored,
                    "needs_confirmation": sorted({e["code"] for e in confirm}),
                }
            )
        # Rank: ready to approve → fewer purchases → more long-stored used → id.
        found.sort(
            key=lambda s: (
                bool(s["needs_confirmation"]),
                len(s["to_buy"]),
                -s["long_stored_used"],
                s["id"],
            )
        )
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
        prefs = dict((conditions or {}).get("preferences") or {})
        options = []
        for option_id, spec in PREFERENCE_OPTIONS.items():
            if all(prefs.get(k) == v for k, v in spec["change"].items()):
                continue  # already applied
            trial = copy.deepcopy(conditions or {})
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
        updated["preferences"] = {**(conditions.get("preferences") or {}), **spec["change"]}
        return updated

    def compose_plan(
        self,
        combinations: list[dict[str, Any]],
        conditions: dict[str, Any],
        inventory: list[dict[str, Any]],
        feedback: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Canonical plan of the best combination not tried yet in this job."""
        if not combinations:
            raise ValueError("compose_plan needs at least one allowed combination")
        history = feedback.get("tried") if isinstance(feedback, dict) else None
        tried = [t for t in history if isinstance(t, str)] if isinstance(history, list) else []
        # All tried: reuse the last one; the graph's retry cap then ends the job.
        last = next((c for c in combinations if tried and c["id"] == tried[-1]), combinations[0])
        chosen = next((c for c in combinations if c["id"] not in tried), last)
        combo = self.catalog.get(chosen["id"], chosen["version"])
        if combo is None:
            raise ValueError(f"unknown combination {chosen['id']} v{chosen['version']}")

        cond = parse(conditions or {}, self.catalog)
        plan = build_core(combo, cond)
        plan.update(
            {
                "review_status": combo["status"],
                "name": combo["name"],
                "split_reason": combo["split"].get("reason"),
                "shortage": shortage(plan["ingredients"], inventory, self.catalog),
                "time": combo["time"],
                "safety_notes": combo.get("safety_notes", []),
                "tried": tried
                if tried[-1:] == [combo["combo_id"]]
                else tried + [combo["combo_id"]],
            }
        )
        return plan

    def validate_plan(
        self,
        plan: dict[str, Any],
        conditions: dict[str, Any],
        inventory: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return rules.validate(plan, conditions, self.catalog, inventory)

    def rebuild_plan(
        self, plan: dict[str, Any], conditions: dict[str, Any], inventory: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """For R6 at approval: the plan to store and show, rebuilt from the reviewed
        combination with the latest conditions and inventory (never the submitted copy)."""
        plan = plan if isinstance(plan, dict) else {}
        combo = self.catalog.get(plan.get("combination_id"), plan.get("combination_version"))
        if combo is None:
            return None
        cond = parse(conditions or {}, self.catalog)
        summary = {"id": combo["combo_id"], "version": combo["version"]}
        summary["challenge_vegetable"] = cond.challenge_vegetable
        return self.compose_plan([summary], conditions, inventory, None)
