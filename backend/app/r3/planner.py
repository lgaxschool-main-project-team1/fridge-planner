"""Canonical plan: what a reviewed combination means under given conditions.

The same function builds the plan in ``compose_plan`` and rebuilds it inside
``validate_plan``. A submitted plan is accepted only if it equals the rebuilt one,
so a plan changed after composing (by an LLM, a client or a stale job) is caught.

Optional ingredients are never dropped: their step text says "있으면" and stays,
so an unsafe optional ingredient blocks the whole combination (rules.py).
Only the challenge options that were not chosen are left out.
"""

import copy
from typing import Any

from app.r3.conditions import Conditions
from app.r3.quantities import merge_amounts

PLAN_SCHEMA = "r3.plan.v1"


def active_rows(combo: dict[str, Any], cond: Conditions) -> list[dict[str, Any]]:
    rows = []
    for row in combo["ingredients"]:
        if row["role"] == "challenge":
            if row["name"] == cond.challenge_vegetable:
                rows.append(row)
            continue
        if row["role"] == "child_finish" and cond.servings["children"] == 0:
            continue
        if row["role"] == "adult_finish" and cond.servings["adults"] == 0:
            continue
        rows.append(row)
    return rows


def challenge_option(combo: dict[str, Any], vegetable: str | None) -> dict[str, Any] | None:
    if vegetable is None:
        return None
    for option in combo["challenge_slot"]["options"]:
        if option["vegetable"] == vegetable:
            return copy.deepcopy(option)
    return None


def steps(combo: dict[str, Any], cond: Conditions) -> list[dict[str, Any]]:
    out = [
        {
            "step_id": f"common-{s['no']}",
            "phase": "common",
            "text": s["text"],
            "minutes": s.get("minutes"),
            "appliance": s.get("appliance"),
        }
        for s in combo["common_steps"]
    ]
    out.append(
        {
            "step_id": "split",
            "phase": "split",
            "text": combo["split"]["instruction"],
            "minutes": None,
            "appliance": None,
            "after_step": combo["split"]["after_step"],
        }
    )
    for who, count in (("adult", cond.servings["adults"]), ("child", cond.servings["children"])):
        if count == 0:
            continue
        out += [
            {
                "step_id": f"{who}-{s['no']}",
                "phase": f"{who}_finish",
                "text": s["text"],
                "minutes": s.get("minutes"),
                "appliance": s.get("appliance"),
            }
            for s in combo["finishes"][who]
        ]
    option = challenge_option(combo, cond.challenge_vegetable)
    if option and option.get("serve"):
        out.append(
            {
                "step_id": "challenge-serve",
                "phase": "child_finish",
                "text": option["serve"],
                "minutes": None,
                "appliance": None,
            }
        )
    return out


def build_core(combo: dict[str, Any], cond: Conditions) -> dict[str, Any]:
    """The comparable part of a plan (no inventory-dependent fields)."""
    return {
        "schema": PLAN_SCHEMA,
        "combination_id": combo["combo_id"],
        "combination_version": combo["version"],
        "servings": dict(cond.servings),
        "steps": steps(combo, cond),
        "challenge": challenge_option(combo, cond.challenge_vegetable),
        "ingredients": merge_amounts(active_rows(combo, cond), cond.servings),
    }


COMPARED_FIELDS = ("schema", "servings", "steps", "challenge", "ingredients")
