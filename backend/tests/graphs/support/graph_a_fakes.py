"""Graph A test doubles shared by graph A and graph B tests (R6 #121 review).

R6/R3 stand-ins, R3 result builders and runner helpers. Not a test module, so
tests import from here instead of from each other.
"""

from conftest import base_conditions
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_a import build_graph_a
from app.graphs.runner import GraphRunner, InMemoryJobLedger

HOUSEHOLD = "house-1"
TOFU = {"ingredient_id": "tofu", "name": "두부"}
SOY = {"ingredient_id": "soy_sauce", "name": "간장"}
SALT = {"ingredient_id": "salt", "name": "소금"}
EGG = {"ingredient_id": "egg", "name": "달걀"}
NO_HINT = {"fridge_zone": None, "frame_region": None}
NO_SAFE_MENU = {"candidates": [], "shopping_ingredients": [], "held_reason": "no_safe_menu"}
TOFU_TO_BUY = {"ingredient_id": "tofu", "unit": "g", "need_min": 150, "need_max": 200}
WITH_EGG_MENU_AND_SHOP = {
    "candidates": [
        {
            "candidate_id": "C002",
            "menu_id": "C002",
            "version": 1,
            "name": "달걀 볶음밥",
            "is_new": True,
            "child_tip": None,
            "main_food_group": "grain",
            "cooking_confirmed": True,
            "family_confirmed": False,
            "photo_targets": [EGG],
            "manual_ingredients": [],
            "pending_presence": [{"ingredient_id": "egg", "name": "달걀", "presence_reason": None}],
        }
    ],
    "shopping_ingredients": [TOFU_TO_BUY],
    "held_reason": None,
}


def menu(photo, manual):
    return {
        "candidate_id": "C001",
        "menu_id": "C001",
        "version": 3,
        "name": "두부 조림",
        "photo_targets": photo,
        "manual_ingredients": manual,
    }


def seen(ingredient_id, status="confirmed"):
    # Reason codes from docs/contracts/fridge_vision.md section 2.
    reason = "appearance_distinct" if status == "confirmed" else "no_visible_evidence"
    return {
        "ingredient_id": ingredient_id,
        "status": status,
        "reason": reason,
        "retake_hint": NO_HINT,
    }


class Tools:
    """R6/R3 stand-ins plus a Vision stub that returns ``results`` per photo."""

    def __init__(self, candidate, results=None, alternatives=None, rechecks=None):
        self.candidate = candidate
        self.results = results or []
        # One R3 answer per call; the last one repeats.
        self.alternatives = alternatives or [NO_SAFE_MENU]
        self.rechecks = rechecks or [plan_ok()]
        self.vision_requests: list[list[str]] = []
        self.a7_calls: list[dict] = []
        self.a8_calls: list[dict] = []
        self.resolution_calls: list[dict] = []
        self.product_ids = {"soy_sauce": "prod-soy"}

    def recheck_plan(self, menu_id, version, conditions, presence, **kw):
        self.a8_calls.append(
            {"menu_id": menu_id, "conditions": conditions, "presence": presence, **kw}
        )
        return self.rechecks[min(len(self.a8_calls), len(self.rechecks)) - 1]

    def load_label_context(self, household_id, ingredient_ids, *, profile_version=None):
        return {
            "current_product_ids": dict(self.product_ids),
            "label_proofs": {"proof-1": {"ingredient_id": "soy_sauce", "status": "confirmed"}},
        }

    def apply_ingredient_resolutions(self, conditions, recheck, resolutions, **kw):
        self.resolution_calls.append({"resolutions": resolutions, **kw})
        if any(r.get("proof_id") == "forged" for r in resolutions):
            raise ValueError("verified proof for the current product label is required")
        excluded = [r["ingredient_id"] for r in resolutions if r["resolution"] == "exclude"]
        unresolved = [r["ingredient_id"] for r in resolutions if r["resolution"] == "unresolved"]
        labels = {
            r["ingredient_id"]: {"status": "confirmed", "product_id": r["product_id"]}
            for r in resolutions
            if r["resolution"] == "label_checked_ok"
        }
        return {
            "conditions": {**conditions, "product_labels": labels},
            "excluded_ingredient_ids": excluded,
            "unresolved_ingredient_ids": unresolved,
            "recheck_count": 1,
        }

    def suggest_alternatives(self, menu_id, version, conditions, presence, **kw):
        self.a7_calls.append(
            {"menu_id": menu_id, "conditions": conditions, "presence": presence, **kw}
        )
        return self.alternatives[min(len(self.a7_calls), len(self.alternatives)) - 1]

    def load_menu_context(self, household_id, meal_date):
        return {"conditions": base_conditions(), "school_source_id": None}

    def build_school_meal(self, schedules, **kw):
        raise AssertionError("no school registered")

    def rank_menus(self, conditions, **kw):
        return {"candidates": [self.candidate], "rejected": []}

    def check_photo_quality(self, image_id):
        return {"ok": True, "reason": None}

    def recognize_ingredients(self, image_id, required):
        self.vision_requests.append([item["ingredient_id"] for item in required])
        return {"photo_quality": "ok", "photo_issues": [], "ingredient_results": self.results}


def plan_ok(to_buy=()):
    rows = [
        {
            "ingredient_id": "tofu",
            "name": "두부",
            "unit": "g",
            "need_min": 150,
            "need_max": 200,
            "presence": "tofu" not in to_buy,
            "presence_reason": None,
            "to_buy": "tofu" in to_buy,
        }
    ]
    return {
        "ok": True,
        "issues": [],
        "needs_confirmation": [],
        "ingredients": rows,
        "basis_servings": {"adult": 2, "child": 1},
        "recheck_count": 0,
    }


def plan_with(issues=(), needs=()):
    return {**plan_ok(), "ok": False, "issues": list(issues), "needs_confirmation": list(needs)}


LABEL_NEED = {
    "type": "label_unchecked",
    "ingredient_id": "soy_sauce",
    "allowed": ["label_checked_ok", "exclude", "unresolved"],
}
LABEL_OK = {
    "ingredient_id": "soy_sauce",
    "resolution": "label_checked_ok",
    "basis": "product_label",
    "product_id": "prod-soy",
    "proof_id": "proof-1",
}


def choose(tools):
    graph = build_graph_a(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    job = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"candidate_id": "C001"})
    return runner, job


def reply(runner, job, value):
    return runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, value, actor_id="parent-1")


def at_approval(rechecks=None, alternatives=None, adult_goal=None, candidate=None):
    """Tofu seen, soy sauce confirmed present, then A8 runs with ``rechecks``."""
    tools = Tools(
        candidate or menu([TOFU], [SOY]),
        results=[seen("tofu")],
        rechecks=rechecks,
        alternatives=alternatives,
    )
    graph = build_graph_a(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    start = {"meal_date": "2026-12-01"}
    if adult_goal:
        start["adult_goal"] = adult_goal
    job = runner.start("job-1", HOUSEHOLD, start)
    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"candidate_id": "C001"})
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(runner, job, {"items": [{"ingredient_id": "soy_sauce", "present": True}]})
    return tools, runner, job
