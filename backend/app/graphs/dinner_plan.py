"""Graph A: dinner plan (docs/04 section 6-1).

Vision and planning/validation work is delegated to ``DinnerPlanTools``
(R1/R6 and R3 own the real implementations). This graph only decides the
flow: when to ask for a photo, retakes, which branch to take on conflicts,
and when to stop and wait for a person.
"""

import copy
from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs.state import CommonState

# Failure defaults from AGENTS.md section 6 (planned, may change in design docs).
MAX_RETAKES = 2
MAX_PLAN_RETRIES = 2
# Proposal: cap condition-change rounds so the conflict loop always ends.
MAX_CONDITION_CHANGES = 2
# Agreed 2026-11-21: the parent gets one chance to fill in missing ingredient
# info; if it is still unclear afterwards the job ends as held/needs_confirmation.
MAX_RESOLUTION_ROUNDS = 1

PROTECTED_CONDITIONS = ("allergies", "required_exclusions")


class DinnerPlanTools(Protocol):
    def load_context(self, household_id: str) -> dict[str, Any]:
        """Return {"conditions": {...}, "inventory": [...], "inventory_fresh": bool}."""

    def check_photo_quality(self, image_id: str) -> dict[str, Any]:
        """Return {"ok": bool, "reason": str | None}."""

    def recognize_fridge(self, image_id: str) -> list[dict[str, Any]]:
        """Return item candidates; quantities keep value/unit/confirmed."""

    def search_allowed_combinations(
        self, conditions: dict[str, Any], inventory: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Return reviewed combinations with allergens already excluded."""

    def suggest_condition_changes(
        self, conditions: dict[str, Any], inventory: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Return options like {"id", "condition_type", "description"}."""

    def apply_condition_change(
        self, conditions: dict[str, Any], option: dict[str, Any]
    ) -> dict[str, Any]:
        """Return updated conditions; must never relax protected conditions."""

    def compose_plan(
        self,
        combinations: list[dict[str, Any]],
        conditions: dict[str, Any],
        inventory: list[dict[str, Any]],
        feedback: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Return a preparation plan built only from the given combinations."""

    def validate_plan(
        self, plan: dict[str, Any], conditions: dict[str, Any], inventory: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Return {"ok": bool, "issues": [...], "needs_confirmation": [...]}.

        Each needs_confirmation item: {"id", "code", "question"?, "resolvable": bool}.
        ``resolvable`` is True only when a parent can check a product label or
        the actual ingredient to fill in the missing information.
        """

    def apply_resolutions(
        self, conditions: dict[str, Any], resolutions: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Return conditions with confirmed ingredient info; never relaxes protected ones."""


class DinnerPlanState(CommonState, total=False):
    conditions: dict[str, Any]
    original_preferences: dict[str, Any]
    inventory: list[dict[str, Any]]
    original_inventory: list[dict[str, Any]]
    inventory_confirmed_in_job: bool
    inventory_fresh: bool
    image_id: str | None
    retake_count: int
    quality_reason: str | None
    candidates: list[dict[str, Any]]
    combinations: list[dict[str, Any]]
    alternatives: list[dict[str, Any]]
    condition_changes: int
    plan: dict[str, Any] | None
    plan_retries: int
    validation: dict[str, Any] | None
    resolution_rounds: int
    ingredient_confirmations: list[dict[str, Any]]
    conditions_before_resolution: dict[str, Any]


def _hold_or(next_node: str):
    def route(state: DinnerPlanState) -> str:
        return "hold" if state.get("hold_reason") else next_node

    return route


def build_dinner_plan_graph(tools: DinnerPlanTools, checkpointer):
    # Every normal path waits for a person, and resume needs a checkpoint.
    if checkpointer is None:
        raise ValueError("dinner plan graph requires a checkpointer")

    def load_context(state: DinnerPlanState) -> dict:
        ctx = tools.load_context(state["household_id"])
        return {
            "stage": "load_context",
            "conditions": ctx["conditions"],
            "original_preferences": copy.deepcopy(ctx["conditions"].get("preferences") or {}),
            "inventory": ctx["inventory"],
            "original_inventory": copy.deepcopy(ctx["inventory"]),
            "inventory_confirmed_in_job": False,
            "inventory_fresh": ctx["inventory_fresh"],
            "retake_count": 0,
            "condition_changes": 0,
            "plan_retries": 0,
            "resolution_rounds": 0,
            "hold_reason": None,
        }

    # Decision 1: ask for a photo only when the confirmed inventory is stale.
    def route_after_context(state: DinnerPlanState) -> str:
        return "search_combinations" if state["inventory_fresh"] else "request_photo"

    def request_photo(state: DinnerPlanState) -> dict:
        answer = interrupt(
            {
                "kind": "submit_fridge_image",
                "target": "fridge",
                "retake_count": state.get("retake_count", 0),
                "reason": state.get("quality_reason"),
            }
        )
        return {"stage": "request_photo", "image_id": answer["image_id"]}

    def check_quality(state: DinnerPlanState) -> dict:
        quality = tools.check_photo_quality(state["image_id"])
        if quality["ok"]:
            return {"stage": "check_quality", "quality_reason": None}
        return {
            "stage": "check_quality",
            "quality_reason": quality.get("reason") or "unknown",
            "retake_count": state.get("retake_count", 0) + 1,
        }

    # Decision 2: retake up to MAX_RETAKES times, then switch to manual input.
    def route_after_quality(state: DinnerPlanState) -> str:
        if state.get("quality_reason") is None:
            return "recognize"
        if state["retake_count"] <= MAX_RETAKES:
            return "request_photo"
        return "confirm_inventory"

    def recognize(state: DinnerPlanState) -> dict:
        return {"stage": "recognize", "candidates": tools.recognize_fridge(state["image_id"])}

    def confirm_inventory(state: DinnerPlanState) -> dict:
        manual = state.get("quality_reason") is not None
        answer = interrupt(
            {
                "kind": "inventory_confirm",
                "manual": manual,
                "candidates": [] if manual else state.get("candidates", []),
            }
        )
        return {
            "stage": "confirm_inventory",
            "inventory": answer["inventory"],
            "inventory_confirmed_in_job": True,
            "inventory_fresh": True,
        }

    def search_combinations(state: DinnerPlanState) -> dict:
        combos = tools.search_allowed_combinations(state["conditions"], state["inventory"])
        update: dict = {"stage": "search_combinations", "combinations": combos}
        if not combos and state.get("condition_changes", 0) >= MAX_CONDITION_CHANGES:
            update["hold_reason"] = "no_allowed_combination"
        return update

    def route_after_search(state: DinnerPlanState) -> str:
        if state.get("hold_reason"):
            return "hold"
        return "compose_plan" if state["combinations"] else "propose_alternatives"

    # Decision 4: offer only changeable preferences, never protected conditions.
    def propose_alternatives(state: DinnerPlanState) -> dict:
        options = tools.suggest_condition_changes(state["conditions"], state["inventory"])
        safe = [o for o in options if o.get("condition_type") == "preference"]
        update: dict = {"stage": "propose_alternatives", "alternatives": safe}
        if not safe:
            update["hold_reason"] = "no_changeable_condition"
        return update

    def choose_condition(state: DinnerPlanState) -> dict:
        options = state["alternatives"]
        answer = interrupt({"kind": "choose_alternative", "options": options})
        # The runner accepts only an offered id or null; null means declined.
        chosen = next((o for o in options if o["id"] == answer["option_id"]), None)
        if chosen is None:
            return {"stage": "choose_condition", "hold_reason": "condition_change_declined"}
        # Snapshot first: the tool gets a copy, so in-place edits cannot move the baseline.
        protected = {
            key: copy.deepcopy(state["conditions"].get(key)) for key in PROTECTED_CONDITIONS
        }
        updated = tools.apply_condition_change(
            copy.deepcopy(state["conditions"]), copy.deepcopy(chosen)
        )
        for key in PROTECTED_CONDITIONS:
            if updated.get(key) != protected[key]:
                raise ValueError(f"condition change must not modify {key}")
        return {
            "stage": "choose_condition",
            "conditions": updated,
            "condition_changes": state.get("condition_changes", 0) + 1,
        }

    # Decision 3 (base/split modules and split timing) lives inside compose_plan.
    def compose_plan(state: DinnerPlanState) -> dict:
        plan = tools.compose_plan(
            state["combinations"],
            state["conditions"],
            state["inventory"],
            state.get("validation"),
        )
        return {"stage": "compose_plan", "plan": plan}

    def validate_plan(state: DinnerPlanState) -> dict:
        result = tools.validate_plan(state["plan"], state["conditions"], state["inventory"])
        update: dict = {"stage": "validate_plan", "validation": result}
        needs = result.get("needs_confirmation") or []
        if needs:
            # Retrying the plan cannot fix unknown ingredients. Ask the parent only
            # when every item can be checked, and only once.
            resolvable = all(item.get("resolvable") is True for item in needs)
            if not resolvable or state.get("resolution_rounds", 0) >= MAX_RESOLUTION_ROUNDS:
                update["hold_reason"] = "needs_confirmation"
        elif not result["ok"]:
            if state.get("plan_retries", 0) >= MAX_PLAN_RETRIES:
                update["hold_reason"] = "validation_failed"
            else:
                update["plan_retries"] = state.get("plan_retries", 0) + 1
        return update

    def route_after_validation(state: DinnerPlanState) -> str:
        if state.get("hold_reason"):
            return "hold"
        if state["validation"].get("needs_confirmation"):
            return "resolve_ingredients"
        return "await_approval" if state["validation"]["ok"] else "compose_plan"

    def resolve_ingredients(state: DinnerPlanState) -> dict:
        items = [
            {key: item[key] for key in ("id", "code", "question") if key in item}
            for item in state["validation"]["needs_confirmation"]
        ]
        answer = interrupt({"kind": "resolve_ingredients", "items": items})
        resolutions = answer["resolutions"]
        # Keep who confirmed what, when and on which basis (docs/04 section 3).
        confirmations = [
            {
                "id": res["id"],
                "basis": res["basis"],
                "data": res.get("data", {}),
                "confirmed_by": answer["confirmed_by"],
                "confirmed_at": answer["confirmed_at"],
            }
            for res in resolutions
            if res["outcome"] == "resolved"
        ]
        history = state.get("ingredient_confirmations", []) + confirmations
        if len(confirmations) != len(resolutions):
            return {
                "stage": "resolve_ingredients",
                "hold_reason": "needs_confirmation",
                "ingredient_confirmations": history,
            }
        protected = {
            key: copy.deepcopy(state["conditions"].get(key)) for key in PROTECTED_CONDITIONS
        }
        updated = tools.apply_resolutions(
            copy.deepcopy(state["conditions"]), copy.deepcopy(resolutions)
        )
        for key in PROTECTED_CONDITIONS:
            if updated.get(key) != protected[key]:
                raise ValueError(f"ingredient resolution must not modify {key}")
        return {
            "stage": "resolve_ingredients",
            "conditions": updated,
            "conditions_before_resolution": copy.deepcopy(state["conditions"]),
            "resolution_rounds": state.get("resolution_rounds", 0) + 1,
            "ingredient_confirmations": history,
        }

    def await_approval(state: DinnerPlanState) -> dict:
        answer = interrupt(
            {"kind": "approve_plan", "plan": state["plan"], "validation": state["validation"]}
        )
        status = "approved" if answer["approved"] else "rejected"
        confirmations = state.get("ingredient_confirmations", [])
        if status == "approved":
            current = tools.load_context(state["household_id"])
            conditions = current["conditions"]
            inventory = current["inventory"]
            fresh = current["inventory_fresh"]
            # A photo confirmation can belong to this job until the server saves it.
            if (
                state.get("inventory_confirmed_in_job")
                and not fresh
                and inventory == state.get("original_inventory")
            ):
                inventory, fresh = state["inventory"], True

            # Carry explicit choices for this dinner into the latest household conditions.
            if state.get("condition_changes"):
                original = state.get("original_preferences", {})
                selected = state["conditions"].get("preferences") or {}
                overrides = {k: v for k, v in selected.items() if original.get(k) != v}
                preferences = conditions.get("preferences")
                if preferences is None or isinstance(preferences, dict):
                    conditions = {
                        **conditions,
                        "preferences": {**(preferences or {}), **overrides},
                    }

            # Keep this job's label check only while the conditions it checked still match.
            if conditions == state.get("conditions_before_resolution"):
                conditions = state["conditions"]

            validation = tools.validate_plan(state["plan"], conditions, inventory)
            if not fresh or not validation["ok"]:
                # A failed rule (new allergy, shopping limit) cannot be fixed by a
                # label check; the parent changes conditions and starts a new job.
                reason = "validation_failed" if validation.get("issues") else "needs_confirmation"
                return {
                    "stage": "await_approval",
                    "validation": validation,
                    "result": {
                        "status": "held",
                        "reason": reason,
                        "ingredient_confirmations": confirmations,
                        "details": {
                            **validation,
                            "ok": False,
                            "inventory_stale": not fresh,
                        },
                    },
                }
        result = {
            "status": status,
            "plan": state["plan"],
            "ingredient_confirmations": confirmations,
        }
        return {"stage": "await_approval", "result": result}

    def hold(state: DinnerPlanState) -> dict:
        reason = state["hold_reason"]
        from_validation = reason in ("needs_confirmation", "validation_failed")
        details = state.get("validation") if from_validation else None
        return {
            "stage": "hold",
            "result": {
                "status": "held",
                "reason": reason,
                "details": details,
                "ingredient_confirmations": state.get("ingredient_confirmations", []),
            },
        }

    builder = StateGraph(DinnerPlanState)
    for name, node in [
        ("load_context", load_context),
        ("request_photo", request_photo),
        ("check_quality", check_quality),
        ("recognize", recognize),
        ("confirm_inventory", confirm_inventory),
        ("search_combinations", search_combinations),
        ("propose_alternatives", propose_alternatives),
        ("choose_condition", choose_condition),
        ("compose_plan", compose_plan),
        ("validate_plan", validate_plan),
        ("resolve_ingredients", resolve_ingredients),
        ("await_approval", await_approval),
        ("hold", hold),
    ]:
        builder.add_node(name, node)

    builder.add_edge(START, "load_context")
    builder.add_conditional_edges(
        "load_context", route_after_context, ["search_combinations", "request_photo"]
    )
    builder.add_edge("request_photo", "check_quality")
    builder.add_conditional_edges(
        "check_quality", route_after_quality, ["recognize", "request_photo", "confirm_inventory"]
    )
    builder.add_edge("recognize", "confirm_inventory")
    builder.add_edge("confirm_inventory", "search_combinations")
    builder.add_conditional_edges(
        "search_combinations", route_after_search, ["compose_plan", "propose_alternatives", "hold"]
    )
    builder.add_conditional_edges(
        "propose_alternatives", _hold_or("choose_condition"), ["choose_condition", "hold"]
    )
    builder.add_conditional_edges(
        "choose_condition", _hold_or("search_combinations"), ["search_combinations", "hold"]
    )
    builder.add_edge("compose_plan", "validate_plan")
    builder.add_conditional_edges(
        "validate_plan",
        route_after_validation,
        ["await_approval", "compose_plan", "resolve_ingredients", "hold"],
    )
    # Re-validate the same plan with the confirmed ingredient info.
    builder.add_conditional_edges(
        "resolve_ingredients", _hold_or("validate_plan"), ["validate_plan", "hold"]
    )
    builder.add_edge("await_approval", END)
    builder.add_edge("hold", END)
    return builder.compile(checkpointer=checkpointer)
