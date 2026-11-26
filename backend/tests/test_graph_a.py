"""Graph A, A4 -> A5-A6: photo targets, manual one-tap items and the next step."""

import pytest
from conftest import all_labels, base_conditions
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_a import build_graph_a
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer
from app.r3.menu_tools import R3MenuTools, _presence_index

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

    def load_label_context(self, household_id, ingredient_ids):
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
        self.a7_calls.append({"menu_id": menu_id, "presence": presence, **kw})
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


def test_seasonings_are_asked_after_photo_without_using_the_budget():
    tools = Tools(menu([TOFU], [SOY, SALT]), results=[seen("tofu")])
    runner, job = choose(tools)
    assert job.pending["required"] == [TOFU]

    job = reply(runner, job, {"image_id": "img-1"})

    # Vision saw only the photo target; seasonings are asked with one tap.
    assert tools.vision_requests == [["tofu"]]
    assert job.pending["kind"] == "confirm_ingredients"
    assert job.pending["final"] is False
    assert [(i["ingredient_id"], i["source"]) for i in job.pending["items"]] == [
        ("soy_sauce", "manual"),
        ("salt", "manual"),
    ]
    items = [
        {"ingredient_id": "soy_sauce", "present": True},
        {"ingredient_id": "salt", "present": True},
    ]
    job = reply(runner, job, {"items": items})

    # Everything present -> A8 recheck -> A9 wait.
    assert job.pending["kind"] == "approve_plan"
    (call,) = tools.a8_calls
    presence = {row["ingredient_id"]: row for row in call["presence"]}
    assert {iid: row["present"] for iid, row in presence.items()} == {
        "tofu": True,
        "soy_sauce": True,
        "salt": True,
    }
    assert presence["soy_sauce"]["presence_reason"] == "parent_yes"
    assert presence["tofu"]["presence_reason"] == "appearance_distinct"
    assert call["recheck_count"] == 0


def test_pantry_flag_reaches_the_question_screen():
    # R3 (#53): only pantry items may share "모두 있어요"; overflow items are not pantry.
    soy = {**SOY, "pantry": True}
    leek = {"ingredient_id": "leek", "name": "대파", "pantry": False}
    tools = Tools(menu([{**TOFU, "pantry": False}], [soy, leek]), results=[seen("tofu")])
    runner, job = choose(tools)

    job = reply(runner, job, {"image_id": "img-1"})

    assert [(i["ingredient_id"], i["source"], i["pantry"]) for i in job.pending["items"]] == [
        ("soy_sauce", "manual", True),
        ("leek", "manual", False),
    ]


def test_vision_cannot_settle_a_seasoning_it_was_not_asked_about():
    # Vision was asked about tofu only but also "confirms" soy sauce. Seasonings are
    # settled only by the parent, so soy sauce must still be asked (CodeRabbit #49).
    tools = Tools(menu([TOFU], [SOY]), results=[seen("tofu"), seen("soy_sauce")])
    runner, job = choose(tools)

    job = reply(runner, job, {"image_id": "img-1"})

    assert tools.vision_requests == [["tofu"]]
    assert job.pending["kind"] == "confirm_ingredients"
    assert [(i["ingredient_id"], i["status"]) for i in job.pending["items"]] == [
        ("soy_sauce", None)
    ]


def test_photo_question_and_seasonings_share_one_screen():
    tools = Tools(menu([TOFU], [SOY]), results=[seen("tofu", "not_seen")])
    runner, job = choose(tools)

    job = reply(runner, job, {"image_id": "img-1"})

    assert [(i["ingredient_id"], i["source"]) for i in job.pending["items"]] == [
        ("tofu", "photo"),
        ("soy_sauce", "manual"),
    ]


def test_seasoning_only_menu_skips_the_photo():
    tools = Tools(menu([], [SOY]))
    runner, job = choose(tools)

    assert job.pending["kind"] == "confirm_ingredients"
    assert job.pending["items"][0]["source"] == "manual"
    assert tools.vision_requests == []
    job = reply(runner, job, {"items": [{"ingredient_id": "soy_sauce", "present": False}]})

    # Missing seasoning -> A7; the fake R3 has no safe menu left.
    (call,) = tools.a7_calls
    assert call["presence"] == [
        {"ingredient_id": "soy_sauce", "present": False, "presence_reason": "parent_no"}
    ]
    assert job.result["reason"] == "no_safe_menu"


def test_without_ingredient_is_passed_to_alternatives():
    tools = Tools(menu([TOFU], []), results=[seen("tofu", "not_seen")])
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})

    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "without": True}]})

    (call,) = tools.a7_calls
    assert call["without_ingredient_ids"] == ["tofu"]
    assert call["presence"][0]["present"] is None
    # A normal question does not use up the budget.
    assert call["confirmation_budget_exhausted"] is False
    assert call["tried_menu_ids"] == []


def test_parent_answers_hand_off_reasons_r3_accepts():
    # Vision misses tofu and egg; the parent says tofu is absent and egg present,
    # and the seasoning is present. R3 rejects a reason that does not match.
    tools = Tools(
        menu([TOFU, EGG], [SOY]),
        results=[seen("tofu", "not_seen"), seen("egg", "not_seen")],
    )
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    items = [
        {"ingredient_id": "tofu", "present": False},
        {"ingredient_id": "egg", "present": True},
        {"ingredient_id": "soy_sauce", "present": True},
    ]
    reply(runner, job, {"items": items})

    # Exactly what the graph sent to A7 must pass R3's own presence check.
    checked = _presence_index(tools.a7_calls[0]["presence"])
    assert checked["tofu"] == (False, "parent_no")
    assert checked["egg"] == (True, "parent_yes")
    assert checked["soy_sauce"] == (True, "parent_yes")


def _missing_tofu(alternatives):
    tools = Tools(menu([TOFU], []), results=[seen("tofu", "not_seen")], alternatives=alternatives)
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": False}]})
    return tools, runner, job


def test_alternative_screen_offers_menus_and_shopping():
    _, _, job = _missing_tofu([WITH_EGG_MENU_AND_SHOP])

    assert job.pending == {
        "kind": "choose_alternative",
        "options": [
            {
                "id": "menu:C002",
                "type": "menu",
                "menu_id": "C002",
                "name": "달걀 볶음밥",
                "is_new": True,
                "child_tip": None,
                "main_food_group": "grain",
                "ask_count": 1,
            },
            {"id": "shop", "type": "shopping", "items": [TOFU_TO_BUY]},
        ],
    }


def test_replacement_menu_asks_only_its_new_ingredient_without_photo():
    tools, runner, job = _missing_tofu([WITH_EGG_MENU_AND_SHOP])

    job = reply(runner, job, {"option_id": "menu:C002"})

    assert job.pending["kind"] == "confirm_ingredients"
    assert job.pending["final"] is True
    assert [item["ingredient_id"] for item in job.pending["items"]] == ["egg"]
    assert len(tools.vision_requests) == 1  # no new photo
    job = reply(runner, job, {"items": [{"ingredient_id": "egg", "present": True}]})

    # The old menu's missing tofu stays recorded but no longer sends us to A7.
    assert job.pending["kind"] == "approve_plan"
    (call,) = tools.a8_calls
    assert call["menu_id"] == "C002"
    assert {row["ingredient_id"]: row["present"] for row in call["presence"]} == {
        "tofu": False,
        "egg": True,
    }
    assert len(tools.a7_calls) == 1


def test_replacement_menu_keeps_pantry_flag_on_recheck():
    # The replacement menu's seasoning must still be groupable ("모두 있어요", R3 #53).
    replacement = {
        **WITH_EGG_MENU_AND_SHOP["candidates"][0],
        "manual_ingredients": [{**SOY, "pantry": True}],
    }
    alternatives = {**WITH_EGG_MENU_AND_SHOP, "candidates": [replacement]}
    _, runner, job = _missing_tofu([alternatives])

    job = reply(runner, job, {"option_id": "menu:C002"})

    items = {i["ingredient_id"]: (i["source"], i["pantry"]) for i in job.pending["items"]}
    assert items == {"egg": ("photo", False), "soy_sauce": ("manual", True)}


def test_second_alternative_round_only_uses_confirmed_ingredients():
    tools, runner, job = _missing_tofu([WITH_EGG_MENU_AND_SHOP, NO_SAFE_MENU])
    job = reply(runner, job, {"option_id": "menu:C002"})

    job = reply(runner, job, {"items": [{"ingredient_id": "egg", "present": False}]})

    second = tools.a7_calls[1]
    assert second["menu_id"] == "C002"
    assert second["confirmation_budget_exhausted"] is True
    assert second["tried_menu_ids"] == ["C001"]
    assert job.result["reason"] == "no_safe_menu"
    assert job.result["details"]["tried_menu_ids"] == ["C001"]


def test_shopping_goes_to_recheck_with_missing_ingredient_false():
    tools, runner, job = _missing_tofu([WITH_EGG_MENU_AND_SHOP])

    job = reply(runner, job, {"option_id": "shop"})

    # Buying intent -> A8 with tofu still false; A8 computes to_buy (R3 #57).
    assert job.pending["kind"] == "approve_plan"
    (call,) = tools.a8_calls
    assert call["menu_id"] == "C001"
    assert call["presence"] == [
        {"ingredient_id": "tofu", "present": False, "presence_reason": "parent_no"}
    ]


def test_declined_alternative_holds():
    _, runner, job = _missing_tofu([WITH_EGG_MENU_AND_SHOP])

    job = reply(runner, job, {"option_id": None})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "alternative_declined"


def test_unoffered_alternative_is_rejected():
    _, runner, job = _missing_tofu([WITH_EGG_MENU_AND_SHOP])

    with pytest.raises(InvalidAnswer):
        reply(runner, job, {"option_id": "menu:C999"})


def test_no_safe_menu_holds_without_waiting():
    _, _, job = _missing_tofu([NO_SAFE_MENU])

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "no_safe_menu"


def test_graph_a_never_reports_approved_before_a9():
    tools = Tools(menu([TOFU], []), results=[seen("tofu")])
    runner, job = choose(tools)

    job = reply(runner, job, {"image_id": "img-1"})

    # A8 passed, but the job waits for the parent instead of approving itself.
    assert job.status == "waiting"
    assert job.pending["kind"] == "approve_plan"
    assert job.result_status is None


class R3Tools(R3MenuTools):
    """Real R3 ranking and A7 Tools; R6 lookup and Vision are stubbed (nothing seen)."""

    def __init__(self, catalog, conditions):
        super().__init__(catalog)
        self._conditions_in = conditions

    def load_menu_context(self, household_id, meal_date):
        return {"conditions": self._conditions_in, "school_source_id": None}

    def build_school_meal(self, schedules, **kw):
        raise AssertionError("no school registered")

    def check_photo_quality(self, image_id):
        return {"ok": True, "reason": None}

    def recognize_ingredients(self, image_id, required):
        results = [seen(item["ingredient_id"], "not_seen") for item in required]
        return {"photo_quality": "ok", "photo_issues": [], "ingredient_results": results}


def test_real_r3_alternatives_accept_what_the_graph_sends(verified_catalog):
    tools = R3Tools(verified_catalog, base_conditions(product_labels=all_labels(verified_catalog)))
    graph = build_graph_a(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    job = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    menu_id = job.pending["options"][0]["candidate_id"]
    job = runner.resume(job.job_id, HOUSEHOLD, "parent", job.version, {"candidate_id": menu_id})
    if job.pending["kind"] == "submit_fridge_image":
        job = reply(runner, job, {"image_id": "img-1"})
    assert job.pending["kind"] == "confirm_ingredients"

    # First ingredient missing, everything else present.
    asked = [item["ingredient_id"] for item in job.pending["items"]]
    items = [{"ingredient_id": iid, "present": i > 0} for i, iid in enumerate(asked)]
    job = reply(runner, job, {"items": items})

    # Real R3 accepted the presence rows and keyword names. The seed catalog has a
    # single verified menu, so no replacement exists and only shopping is offered.
    assert job.pending["kind"] == "choose_alternative"
    assert [option["id"] for option in job.pending["options"]] == ["shop"]
    assert job.pending["options"][0]["items"][0]["ingredient_id"] == asked[0]
