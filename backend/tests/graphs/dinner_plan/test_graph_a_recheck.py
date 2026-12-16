"""Graph A, A8 recheck and A9 approval (planning doc 14:38 p.13, state.md section 6)."""

import pytest
from conftest import all_labels, base_conditions
from graph_a_fakes import (
    LABEL_NEED,
    LABEL_OK,
    NO_SAFE_MENU,
    SOY,
    TOFU,
    Tools,
    at_approval,
    choose,
    menu,
    plan_ok,
    plan_with,
    reply,
    seen,
)
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_a import build_graph_a
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer
from app.planning.menu_tools import R3MenuTools

HOUSEHOLD = "house-1"
ALLERGEN_HIT = {"code": "allergen_hit", "rule": "allergy", "target": {}, "message": ""}
CONDITIONS_INVALID = {"code": "conditions_invalid", "rule": "conditions", "target": {}}
MENU_UNAVAILABLE = {"code": "menu_unavailable", "rule": "integrity", "target": {}}
ALLERGY_NEED = {
    "type": "allergy_unknown",
    "ingredient_id": "soy_sauce",
    "allergen": "soybean",
    "allowed": ["exclude", "unresolved"],
}


# --- A8 ----------------------------------------------------------------------


def test_recheck_uses_latest_product_ids():
    tools, _, job = at_approval()
    assert job.pending["kind"] == "approve_plan"
    (call,) = tools.a8_calls
    # R3 counts a label only for the current product, so A8 always sends it.
    assert call["conditions"]["current_product_ids"] == {"soy_sauce": "prod-soy"}
    assert call["excluded_ingredient_ids"] == []


def test_a8_and_a9_use_latest_allergy_conditions(monkeypatch):
    snapshots = iter(
        [
            ("known", ["대두"]),  # A1 최초 조회
            ("unknown", []),  # A8 재검사 전 철회
            ("known", ["밀"]),  # A9 승인 전 재동의 후 수정
        ]
    )

    def load_menu_context(self, household_id, meal_date):
        status, allergies = next(snapshots)
        return {
            "conditions": {
                **base_conditions(),
                "allergy_status": status,
                "allergies": allergies,
            },
            "school_source_id": None,
        }

    monkeypatch.setattr(Tools, "load_menu_context", load_menu_context)

    tools, runner, job = at_approval()
    assert job.pending["kind"] == "approve_plan"
    assert tools.a8_calls[0]["conditions"]["allergy_status"] == "unknown"
    assert tools.a8_calls[0]["conditions"]["allergies"] == []

    reply(runner, job, {"approved": True})

    assert tools.a8_calls[-1]["conditions"]["allergy_status"] == "known"
    assert tools.a8_calls[-1]["conditions"]["allergies"] == ["밀"]


@pytest.mark.parametrize("latest_servings", [{"adults": 1, "children": 2}, None])
def test_a8_refreshes_or_clears_initial_servings(monkeypatch, latest_servings):
    initial = base_conditions(servings={"adults": 3, "children": 0})
    latest = base_conditions()
    if latest_servings is None:
        del latest["servings"]
    else:
        latest["servings"] = latest_servings
    snapshots = iter([initial, latest])

    def load_menu_context(self, household_id, meal_date):
        return {"conditions": next(snapshots), "school_source_id": None}

    monkeypatch.setattr(Tools, "load_menu_context", load_menu_context)

    tools, _, job = at_approval()
    assert job.pending["kind"] == "approve_plan"
    conditions = tools.a8_calls[0]["conditions"]
    if latest_servings is None:
        assert "servings" not in conditions
    else:
        assert conditions["servings"] == latest_servings


@pytest.mark.parametrize("latest_exclusions", [["양파"], None])
def test_a8_refreshes_or_clears_required_exclusions(monkeypatch, latest_exclusions):
    initial = base_conditions(required_exclusions=["당근"])
    latest = base_conditions()
    if latest_exclusions is None:
        del latest["required_exclusions"]
    else:
        latest["required_exclusions"] = latest_exclusions
    snapshots = iter([initial, latest])

    def load_menu_context(self, household_id, meal_date):
        return {"conditions": next(snapshots), "school_source_id": None}

    monkeypatch.setattr(Tools, "load_menu_context", load_menu_context)

    tools, _, job = at_approval()
    assert job.pending["kind"] == "approve_plan"
    conditions = tools.a8_calls[0]["conditions"]
    if latest_exclusions is None:
        assert "required_exclusions" not in conditions
    else:
        assert conditions["required_exclusions"] == latest_exclusions


def test_label_check_round_then_recheck_reaches_approval():
    tools, runner, job = at_approval(rechecks=[plan_with(needs=[LABEL_NEED]), plan_ok()])
    assert job.pending == {
        "kind": "resolve_ingredients",
        "items": [
            {
                "ingredient_id": "soy_sauce",
                "name": "간장",
                "checks": [{"type": "label_unchecked"}],
                "allowed": ["label_checked_ok", "exclude", "unresolved"],
            }
        ],
    }

    job = reply(runner, job, {"items": [LABEL_OK]})

    assert job.pending["kind"] == "approve_plan"
    (applied,) = tools.resolution_calls
    assert applied["current_product_ids"] == {"soy_sauce": "prod-soy"}
    assert "proof-1" in applied["label_proofs"]
    second = tools.a8_calls[1]
    assert second["recheck_count"] == 1
    assert second["conditions"]["product_labels"]["soy_sauce"]["product_id"] == "prod-soy"


def test_label_confirmation_uses_allergies_updated_while_waiting(monkeypatch):
    initial = {**base_conditions(), "allergy_status": "unknown", "allergies": []}
    latest = {**initial, "allergy_status": "known", "allergies": ["대두"]}

    def load_unknown(self, household_id, meal_date):
        return {"conditions": initial, "school_source_id": None}

    monkeypatch.setattr(Tools, "load_menu_context", load_unknown)
    tools, runner, job = at_approval(rechecks=[plan_with(needs=[LABEL_NEED]), plan_ok()])
    assert job.pending["kind"] == "resolve_ingredients"

    def load_latest(household_id, meal_date):
        assert household_id == HOUSEHOLD
        assert meal_date == "2026-12-01"
        return {"conditions": latest, "school_source_id": None}

    apply_resolutions = tools.apply_ingredient_resolutions
    observed = []

    def capture_conditions(conditions, recheck, resolutions, **kwargs):
        observed.append((conditions["allergy_status"], conditions["allergies"]))
        return apply_resolutions(conditions, recheck, resolutions, **kwargs)

    monkeypatch.setattr(tools, "load_menu_context", load_latest)
    monkeypatch.setattr(tools, "apply_ingredient_resolutions", capture_conditions)

    job = reply(runner, job, {"items": [LABEL_OK]})

    assert observed == [("known", ["대두"])]
    assert job.pending["kind"] == "approve_plan"


def test_label_confirmation_shows_product_and_facts_doubts():
    need = {
        **LABEL_NEED,
        "product_id": "prod-soy",
        "facts_doubts": ["allergy_numbers_missing"],
    }
    _, _, job = at_approval(rechecks=[plan_with(needs=[need])])

    assert job.pending["items"][0]["checks"] == [
        {
            "type": "label_unchecked",
            "product_id": "prod-soy",
            "facts_doubts": ["allergy_numbers_missing"],
        }
    ]


def test_label_check_shows_the_current_product_or_none():
    # R3 #186: the current product is always named; without one, no label check.
    shown = {**LABEL_NEED, "product_id": "prod-soy"}
    unknown = {
        **LABEL_NEED,
        "ingredient_id": "oil",
        "product_id": None,
        "allowed": ["exclude", "unresolved"],
    }
    _, _, job = at_approval(rechecks=[plan_with(needs=[shown, unknown])])

    soy, oil = job.pending["items"]
    assert soy["checks"] == [{"type": "label_unchecked", "product_id": "prod-soy"}]
    assert "label_checked_ok" in soy["allowed"]
    assert oil["checks"] == [{"type": "label_unchecked", "product_id": None}]
    assert oil["allowed"] == ["exclude", "unresolved"]


def test_label_answer_for_another_product_can_be_sent_again():
    need = {**LABEL_NEED, "product_id": "prod-soy"}
    _, runner, job = at_approval(rechecks=[plan_with(needs=[need]), plan_ok()])
    waiting = (job.status, job.version, job.pending)

    with pytest.raises(InvalidAnswer, match="product shown"):
        reply(runner, job, {"items": [{**LABEL_OK, "product_id": "prod-other"}]})
    row = runner._ledger.get(job.job_id)
    assert (row.status, row.version, row.pending) == waiting  # same version, answer again

    job = reply(runner, job, {"items": [LABEL_OK]})
    assert job.pending["kind"] == "approve_plan"


def test_unresolved_answer_holds_and_records_confirmer():
    _, runner, job = at_approval(rechecks=[plan_with(needs=[LABEL_NEED])])
    answer = {"items": [{"ingredient_id": "soy_sauce", "resolution": "unresolved"}]}

    job = reply(runner, job, answer)

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"
    (record,) = job.result["details"]["ingredient_resolutions"]
    assert record["resolution"] == "unresolved"
    assert record["confirmed_by"] == {"role": "parent", "id": "parent-1"}
    assert record["confirmed_at"]


def test_forged_label_proof_holds_instead_of_failing():
    _, runner, job = at_approval(rechecks=[plan_with(needs=[LABEL_NEED])])

    job = reply(runner, job, {"items": [{**LABEL_OK, "proof_id": "forged"}]})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"


def test_excluded_ingredient_comes_back_as_allergen_hit_and_goes_to_alternatives():
    tools, runner, job = at_approval(
        rechecks=[plan_with(needs=[LABEL_NEED]), plan_with(issues=[ALLERGEN_HIT])],
        alternatives=[NO_SAFE_MENU],
    )

    job = reply(runner, job, {"items": [{"ingredient_id": "soy_sauce", "resolution": "exclude"}]})

    assert tools.a8_calls[1]["excluded_ingredient_ids"] == ["soy_sauce"]
    # The exclusion is passed to A7 as well (R3 #57).
    (a7,) = tools.a7_calls
    assert a7["excluded_ingredient_ids"] == ["soy_sauce"]
    assert job.result["reason"] == "no_safe_menu"


def test_second_confirmation_round_is_not_offered():
    _, runner, job = at_approval(
        rechecks=[plan_with(needs=[LABEL_NEED]), plan_with(needs=[LABEL_NEED])]
    )

    job = reply(runner, job, {"items": [LABEL_OK]})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"


def test_condition_problem_holds_as_validation_failed():
    _, _, job = at_approval(rechecks=[plan_with(issues=[CONDITIONS_INVALID])])

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "validation_failed"
    assert job.result["details"]["issues"] == [CONDITIONS_INVALID]


def test_menu_only_problem_goes_to_alternatives():
    tools, _, job = at_approval(
        rechecks=[plan_with(issues=[MENU_UNAVAILABLE])], alternatives=[NO_SAFE_MENU]
    )

    assert len(tools.a7_calls) == 1
    assert job.result["reason"] == "no_safe_menu"


@pytest.mark.parametrize(
    "code",
    ["challenge_unavailable", "challenge_awareness_missing", "portion_out_of_range"],
)
def test_menu_specific_rules_go_to_alternatives(code):
    # Another reviewed menu may pass these, and A7 re-checks them (R3 #64).
    issue = {"code": code, "rule": "form", "target": {}}
    tools, _, job = at_approval(rechecks=[plan_with(issues=[issue])], alternatives=[NO_SAFE_MENU])

    assert len(tools.a7_calls) == 1
    assert job.result["reason"] == "no_safe_menu"


@pytest.mark.parametrize(
    "code",
    ["allergy_status_missing", "allergy_unresolved", "exclusion_unresolved", "meal_mapping_failed"],
)
def test_condition_rules_hold_as_validation_failed(code):
    issue = {"code": code, "rule": "allergy", "target": {}}
    tools, _, job = at_approval(rechecks=[plan_with(issues=[issue])])

    assert tools.a7_calls == []
    assert job.result["reason"] == "validation_failed"


def test_new_menu_after_buying_choice_is_checked_before_recheck():
    # Buy (A7) -> A8 finds a menu-only problem -> A7 again -> new menu. The old
    # "buy" choice must not skip the new menu's ingredient check (CodeRabbit #64).
    egg = {"ingredient_id": "egg", "name": "달걀"}
    replacement = {
        "candidate_id": "C002",
        "menu_id": "C002",
        "version": 1,
        "name": "달걀 볶음밥",
        "photo_targets": [egg],
        "manual_ingredients": [],
        "pending_presence": [{"ingredient_id": "egg", "name": "달걀", "presence_reason": None}],
    }
    shop = {"ingredient_id": "tofu", "unit": "g", "need_min": 150, "need_max": 200}
    first_a7 = {"candidates": [], "shopping_ingredients": [shop], "held_reason": None}
    second_a7 = {"candidates": [replacement], "shopping_ingredients": [], "held_reason": None}
    tools = Tools(
        menu([TOFU], []),
        results=[seen("tofu", "not_seen")],
        alternatives=[first_a7, second_a7],
        rechecks=[plan_with(issues=[MENU_UNAVAILABLE]), plan_ok()],
    )
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": False}]})
    job = reply(runner, job, {"option_id": "shop"})  # -> A8 -> menu_unavailable -> A7
    assert job.pending["kind"] == "choose_alternative"

    job = reply(runner, job, {"option_id": "menu:C002"})

    # The new menu's egg is asked first; A8 is not reached with egg unsettled.
    assert job.pending["kind"] == "confirm_ingredients"
    assert [item["ingredient_id"] for item in job.pending["items"]] == ["egg"]
    assert len(tools.a8_calls) == 1
    job = reply(runner, job, {"items": [{"ingredient_id": "egg", "present": True}]})
    assert job.pending["kind"] == "approve_plan"
    assert tools.a8_calls[1]["menu_id"] == "C002"


def test_presence_not_ready_is_a_graph_error():
    not_ready = {"code": "presence_not_ready", "rule": "inventory", "target": {}}
    with pytest.raises(RuntimeError, match="unsettled"):
        at_approval(rechecks=[plan_with(issues=[not_ready])])


def test_allergy_unknown_never_offers_label_check():
    _, runner, job = at_approval(rechecks=[plan_with(needs=[LABEL_NEED, ALLERGY_NEED])])

    (item,) = job.pending["items"]
    assert item["allowed"] == ["exclude", "unresolved"]
    assert {c["type"] for c in item["checks"]} == {"label_unchecked", "allergy_unknown"}
    with pytest.raises(InvalidAnswer, match="not allowed"):
        reply(runner, job, {"items": [LABEL_OK]})


@pytest.mark.parametrize(
    "bad",
    [
        {"items": []},
        {"items": [{"ingredient_id": "soy_sauce", "resolution": "maybe"}]},
        {"items": [{**LABEL_OK, "basis": "actual_ingredient"}]},
        {"items": [{k: v for k, v in LABEL_OK.items() if k != "proof_id"}]},
        {"items": [{**LABEL_OK, "product_id": ""}]},
        {"items": [{**LABEL_OK, "label_hash": " "}]},
        {"items": [{**LABEL_OK, "label_hash": 42}]},
        {"items": [LABEL_OK, LABEL_OK]},
        {"items": [{**LABEL_OK, "ingredient_id": "tofu"}]},
    ],
)
def test_invalid_resolution_answers_are_rejected(bad):
    _, runner, job = at_approval(rechecks=[plan_with(needs=[LABEL_NEED]), plan_ok()])

    with pytest.raises(InvalidAnswer):
        reply(runner, job, bad)
    # Rejected before the claim: the same version still accepts a valid answer.
    assert reply(runner, job, {"items": [LABEL_OK]}).pending["kind"] == "approve_plan"


# --- A9 ----------------------------------------------------------------------


def test_approval_screen_shows_plan_and_adult_goal_note():
    _, _, job = at_approval(rechecks=[plan_ok(to_buy=("tofu",))], adult_goal="평소대로")

    pending = job.pending
    assert pending["menu"] == {"menu_id": "C001", "name": "두부 조림", "child_tip": None}
    assert pending["ingredients"][0]["to_buy"] is True
    assert pending["basis_servings"] == {"adult": 2, "child": 1}
    assert pending["adult_goal"] == "평소대로"


def test_parent_approval_rechecks_then_approves_with_to_buy():
    tools, runner, job = at_approval(rechecks=[plan_ok(to_buy=("tofu",))])

    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["to_buy"] == ["tofu"]
    # An older R3 result without the graph B fields: name falls back, nothing guessed.
    assert job.result["menu"] == {"menu_id": "C001", "version": 3, "name": "두부 조림"}
    assert job.result["challenge_vegetable"] is None
    assert job.result["food_groups"] == []
    assert len(tools.a8_calls) == 2  # A8, then again on approval


def test_changed_servings_need_approval_of_updated_plan(monkeypatch):
    updated = {**plan_ok(to_buy=("tofu",)), "basis_servings": {"adult": 1, "child": 2}}
    updated["ingredients"][0].update(need_min=180, need_max=240)
    tools, runner, job = at_approval(rechecks=[plan_ok(), updated])
    first_version = job.version
    assert job.pending["basis_servings"] == {"adult": 2, "child": 1}
    assert job.pending["servings_changed"] is False

    latest = base_conditions(servings={"adults": 1, "children": 2})
    monkeypatch.setattr(
        tools,
        "load_menu_context",
        lambda household_id, meal_date: {"conditions": latest, "school_source_id": None},
    )
    job = reply(runner, job, {"approved": True})

    assert job.version > first_version
    assert (job.status, job.result_status) == ("waiting", None)
    assert job.pending["kind"] == "approve_plan"
    assert job.pending["servings_changed"] is True  # R4 tells the parent why it is back
    assert job.pending["basis_servings"] == updated["basis_servings"]
    assert job.pending["ingredients"][0]["need_max"] == 240
    assert job.pending["ingredients"][0]["to_buy"] is True

    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["basis_servings"] == updated["basis_servings"]
    assert job.result["to_buy"] == ["tofu"]
    assert [call["conditions"]["servings"] for call in tools.a8_calls] == [
        {"adults": 2, "children": 1},
        latest["servings"],
        latest["servings"],
    ]


@pytest.mark.parametrize(
    ("challenge_vegetable", "food_groups"),
    [("브로콜리", ["단백질", "채소"]), (None, ["단백질"])],
)
def test_approved_result_uses_final_recheck_for_graph_b(challenge_vegetable, food_groups):
    first = {
        **plan_ok(),
        "name": "초안 메뉴",
        "challenge_vegetable": "당근",
        "food_groups": ["곡류"],
    }
    final = {
        **plan_ok(),
        "name": "두부 브로콜리 조림",
        "challenge_vegetable": challenge_vegetable,
        "food_groups": food_groups,
    }
    _, runner, job = at_approval(rechecks=[first, final])

    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["menu"] == {"menu_id": "C001", "version": 3, "name": final["name"]}
    assert job.result["challenge_vegetable"] == challenge_vegetable
    assert job.result["food_groups"] == food_groups
    assert "plan_id" not in job.result


@pytest.mark.parametrize(
    ("vegetable", "guide", "expected"),
    [
        (
            "브로콜리",
            {"form": "데친 송이 2~3개", "prep": "2~3분 데친다", "serve": "따로 놓는다", "x": "y"},
            {"form": "데친 송이 2~3개", "prep": "2~3분 데친다", "serve": "따로 놓는다"},
        ),
        ("브로콜리", {"form": " ", "prep": 3}, None),
        ("브로콜리", "데친다", None),
        (None, {"form": "데친 송이 2~3개"}, None),
    ],
)
def test_approved_result_carries_only_a_valid_challenge_guide(vegetable, guide, expected):
    # #375 R3 review: the parent sees how to prepare the challenge piece after approval.
    final = {**plan_ok(), "challenge_vegetable": vegetable, "challenge_guide": guide}
    _, runner, job = at_approval(rechecks=[plan_ok(), final])

    job = reply(runner, job, {"approved": True})

    assert job.result["challenge_guide"] == expected


@pytest.mark.parametrize(
    ("served", "vegetable", "groups"),
    [
        ({"name": None, "challenge_vegetable": " ", "food_groups": None}, None, []),
        ({"name": "", "challenge_vegetable": 3, "food_groups": "채소"}, None, []),
        ({"food_groups": ["채소", None, "", "채소", 1, "곡류"]}, None, ["채소", "곡류"]),
    ],
)
def test_malformed_graph_b_fields_are_not_passed_on(served, vegetable, groups):
    _, runner, job = at_approval(rechecks=[plan_ok(), {**plan_ok(), **served}])

    job = reply(runner, job, {"approved": True})

    assert job.result["menu"]["name"] == "두부 조림"
    assert job.result["challenge_vegetable"] == vegetable
    assert job.result["food_groups"] == groups


@pytest.mark.parametrize("candidate_name", [None, " "])
def test_plan_without_any_menu_name_is_held_not_approved(candidate_name):
    # Graph B needs the menu name (R6 #121): never approve a plan it cannot record.
    unnamed = {**menu([TOFU], [SOY]), "name": candidate_name}
    _, runner, job = at_approval(
        rechecks=[plan_ok(), {**plan_ok(), "name": None}], candidate=unnamed
    )

    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "validation_failed"
    assert [i["code"] for i in job.result["details"]["issues"]] == ["menu_name_missing"]


def test_parent_rejection():
    _, runner, job = at_approval()

    job = reply(runner, job, {"approved": False})

    assert (job.status, job.result_status) == ("done", "rejected")


def test_new_allergy_while_waiting_holds_as_validation_failed():
    _, runner, job = at_approval(rechecks=[plan_ok(), plan_with(issues=[ALLERGEN_HIT])])

    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "validation_failed"
    assert job.result["details"]["menu_unavailable"] is False


def test_product_change_while_waiting_holds_as_needs_confirmation():
    tools, runner, job = at_approval(rechecks=[plan_ok(), plan_with(needs=[LABEL_NEED])])
    tools.product_ids = {"soy_sauce": "prod-new"}

    job = reply(runner, job, {"approved": True})

    assert job.result["reason"] == "needs_confirmation"
    assert tools.a8_calls[1]["conditions"]["current_product_ids"] == {"soy_sauce": "prod-new"}


def test_menu_retired_while_waiting_is_flagged():
    _, runner, job = at_approval(rechecks=[plan_ok(), plan_with(issues=[MENU_UNAVAILABLE])])

    job = reply(runner, job, {"approved": True})

    assert job.result["reason"] == "validation_failed"
    assert job.result["details"]["menu_unavailable"] is True


# --- Real R3 recheck ---------------------------------------------------------


class R3Tools(R3MenuTools):
    """Real R3 ranking/recheck; R6 lookups and Vision are stubbed."""

    def __init__(self, catalog, conditions):
        super().__init__(catalog)
        self._conditions_in = conditions
        self.product_facts = {}
        self.label_proofs = {}
        self._products = {iid: label["product_id"] for iid, label in all_labels(catalog).items()}

    def load_menu_context(self, household_id, meal_date):
        return {"conditions": self._conditions_in, "school_source_id": None}

    def build_school_meal(self, schedules, **kw):
        raise AssertionError("no school registered")

    def check_photo_quality(self, image_id):
        return {"ok": True, "reason": None}

    def recognize_ingredients(self, image_id, required):
        results = [seen(item["ingredient_id"]) for item in required]
        return {"photo_quality": "ok", "photo_issues": [], "ingredient_results": results}

    def load_label_context(self, household_id, ingredient_ids, *, profile_version=None):
        return {
            "current_product_ids": dict(self._products),
            "product_facts": self.product_facts,
            "label_proofs": self.label_proofs,
        }


def real_recheck(tools):
    runner = GraphRunner(build_graph_a(tools, InMemorySaver()), "dinner_plan", InMemoryJobLedger())
    job = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    menu_id = job.pending["options"][0]["candidate_id"]
    job = reply(runner, job, {"candidate_id": menu_id})
    if job.pending["kind"] == "submit_fridge_image":
        job = reply(runner, job, {"image_id": "img-1"})
    if job.pending["kind"] == "confirm_ingredients":
        items = [
            {"ingredient_id": i["ingredient_id"], "present": True} for i in job.pending["items"]
        ]
        job = reply(runner, job, {"items": items})
    return runner, job


@pytest.mark.parametrize("child_count", [0, 1])
def test_real_approval_carries_child_tip(verified_catalog, child_count):
    conditions = base_conditions(
        servings={"adults": 2, "children": child_count},
        product_labels=all_labels(verified_catalog),
    )
    tools = R3Tools(verified_catalog, conditions)
    runner, job = real_recheck(tools)
    assert job.pending["kind"] == "approve_plan"
    expected = verified_catalog.get("C001", 1)["split"]["instruction"] if child_count else None
    assert job.pending["menu"]["child_tip"] == expected

    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["child_tip"] == expected


@pytest.mark.parametrize("label_state", ["legacy", "unchanged", "changed", "missing"])
def test_real_r3_recheck_checks_current_label_hash(verified_catalog, label_state):
    labels = all_labels(verified_catalog)
    if label_state != "legacy":
        for label in labels.values():
            label["label_hash"] = "sha256:original"
    tools = R3Tools(verified_catalog, base_conditions(product_labels=labels, allergies=["땅콩"]))
    if label_state != "legacy":
        tools.product_facts = {
            ingredient_id: {
                "product_id": label["product_id"],
                "label_hash": label["label_hash"],
                "allergy_numbers": [],
            }
            for ingredient_id, label in labels.items()
        }
    runner, job = real_recheck(tools)

    assert job.pending["kind"] == "approve_plan"
    if label_state in ("changed", "missing"):
        ingredient_id = next(
            item["ingredient_id"]
            for item in job.pending["ingredients"]
            if item["ingredient_id"] in tools.product_facts
        )
        tools.product_facts = {
            **tools.product_facts,
            ingredient_id: {
                **tools.product_facts[ingredient_id],
                "label_hash": "sha256:updated" if label_state == "changed" else " ",
            },
        }
        job = reply(runner, job, {"approved": True})
        assert (job.status, job.result_status) == ("done", "held")
        assert job.result["reason"] == "needs_confirmation"
        assert any(
            item["type"] == "label_unchecked" and item["ingredient_id"] == ingredient_id
            for item in job.result["details"]["needs_confirmation"]
        )
        if label_state == "missing":
            check = next(
                item
                for item in job.result["details"]["needs_confirmation"]
                if item["ingredient_id"] == ingredient_id
            )
            assert check["facts_doubts"] == ["facts_label_hash_missing"]
        return

    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["to_buy"] == []
    assert job.result["ingredients"]
    # Graph B start input from the real R3 recheck (#91).
    combo = next(
        c for c in verified_catalog.combos if c["combo_id"] == job.result["menu"]["menu_id"]
    )
    assert job.result["menu"]["name"] == combo["name"]
    assert isinstance(job.result["food_groups"], list)
    assert job.result["food_groups"]  # reviewed main category is known


@pytest.mark.parametrize(
    ("current_hash", "seen_hash", "approved"),
    [
        ("sha256:H1", "sha256:H1", True),
        ("sha256:H2", "sha256:H1", False),
        ("sha256:H2", "sha256:H2", False),
    ],
)
def test_real_r3_resolution_checks_hash_seen_by_parent(
    verified_catalog, current_hash, seen_hash, approved
):
    labels = all_labels(verified_catalog)
    ingredient_id = next(
        item["ingredient_id"]
        for item in verified_catalog.combos[0]["ingredients"]
        if item["ingredient_id"] in labels
    )
    tools = R3Tools(verified_catalog, base_conditions(product_labels=labels, allergies=["땅콩"]))
    original_product = labels[ingredient_id]["product_id"]
    tools.product_facts = {
        ingredient_id: {
            "product_id": original_product,
            "label_hash": "sha256:H1",
            "allergy_numbers": [],
        }
    }
    runner, job = real_recheck(tools)
    assert job.pending["kind"] == "resolve_ingredients"
    assert [item["ingredient_id"] for item in job.pending["items"]] == [ingredient_id]

    # The current source may advance while the pending screen still shows H1.
    product_id = original_product
    assert job.pending["items"][0]["checks"][0]["product_id"] == product_id
    tools.product_facts = {
        ingredient_id: {
            **tools.product_facts[ingredient_id],
            "product_id": product_id,
            "label_hash": current_hash,
        }
    }
    tools.label_proofs = {
        "new-proof": {
            "ingredient_id": ingredient_id,
            "product_id": product_id,
            "status": "confirmed",
            "allergens": [],
            "label_hash": current_hash,
        }
    }
    job = reply(
        runner,
        job,
        {
            "items": [
                {
                    "ingredient_id": ingredient_id,
                    "resolution": "label_checked_ok",
                    "basis": "product_label",
                    "product_id": product_id,
                    "proof_id": "new-proof",
                    "label_hash": seen_hash,
                }
            ]
        },
    )
    if not approved:
        assert (job.status, job.result_status) == ("done", "held")
        assert job.result["reason"] == "needs_confirmation"
    else:
        assert job.pending["kind"] == "approve_plan"
        job = reply(runner, job, {"approved": True})
        assert (job.status, job.result_status) == ("done", "approved")


@pytest.mark.parametrize("through_a8", [False, True])
def test_a7_uses_latest_household_allergies(monkeypatch, through_a8):
    snapshots = iter([[], ["밀"], ["대두"]] if through_a8 else [[], ["대두"]])
    lookups = []

    def load_menu_context(self, household_id, meal_date):
        assert household_id == HOUSEHOLD
        assert meal_date == "2026-12-01"
        lookups.append((household_id, meal_date))
        return {
            "conditions": {
                **base_conditions(),
                "allergy_status": "known",
                "allergies": next(snapshots),
                "confirmed_menus": {"C002": len(lookups)},
            },
            "school_source_id": None,
        }

    monkeypatch.setattr(Tools, "load_menu_context", load_menu_context)
    tools = Tools(
        menu([TOFU], [SOY]),
        results=[seen("tofu")],
        rechecks=[plan_with(issues=[MENU_UNAVAILABLE])],
        alternatives=[NO_SAFE_MENU],
    )
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(
        runner,
        job,
        {"items": [{"ingredient_id": "soy_sauce", "present": through_a8}]},
    )

    assert job.result["reason"] == "no_safe_menu"
    (alternative,) = tools.a7_calls
    assert alternative["conditions"]["allergies"] == ["대두"]
    assert alternative["conditions"]["confirmed_menus"] == {"C002": len(lookups)}
    if through_a8:
        (recheck,) = tools.a8_calls
        assert recheck["conditions"]["allergies"] == ["밀"]
        assert len(lookups) == 3
    else:
        assert tools.a8_calls == []
        assert len(lookups) == 2


def test_a9_drops_challenge_that_became_invalid_while_waiting(monkeypatch):
    status = "keep"
    vegetable = "브로콜리"

    def load_menu_context(self, household_id, meal_date):
        return {
            "conditions": base_conditions(),
            "household_challenge": {"vegetable": vegetable, "start_date": "2026-11-28"},
        }

    def suggest_next_challenge(self, conditions, **kwargs):
        return {"status": status, "vegetable": vegetable}

    recheck_plan = Tools.recheck_plan

    def recheck_with_challenge(self, menu_id, version, conditions, presence, **kwargs):
        result = recheck_plan(self, menu_id, version, conditions, presence, **kwargs)
        return {**result, "challenge_vegetable": conditions.get("challenge", {}).get("vegetable")}

    monkeypatch.setattr(Tools, "load_menu_context", load_menu_context)
    monkeypatch.setattr(Tools, "suggest_next_challenge", suggest_next_challenge, raising=False)
    monkeypatch.setattr(Tools, "recheck_plan", recheck_with_challenge)
    tools, runner, job = at_approval()
    assert job.pending["kind"] == "approve_plan"
    assert tools.a8_calls[-1]["conditions"]["challenge"] == {"vegetable": vegetable}

    status = "current_invalid"
    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert "challenge" not in tools.a8_calls[-1]["conditions"]
    assert job.result["challenge_vegetable"] is None


@pytest.mark.parametrize(
    ("at_a1", "at_a9", "served"),
    [
        ("브로콜리", "브로콜리", "브로콜리"),  # unchanged: the planned challenge stays
        ("브로콜리", "당근", None),  # replaced while waiting: no challenge tonight
        (None, "당근", None),  # set while waiting: the menu was not chosen for it
    ],
)
def test_a9_keeps_only_the_vegetable_the_menu_was_chosen_for(monkeypatch, at_a1, at_a9, served):
    """#233 R6 review: a household change during the A9 wait never holds the dinner."""
    saved = {"vegetable": at_a1}

    def load_menu_context(self, household_id, meal_date):
        current = saved["vegetable"]
        return {
            "conditions": base_conditions(),
            "household_challenge": current and {"vegetable": current, "start_date": "2026-11-28"},
        }

    def suggest_next_challenge(self, conditions, **kwargs):
        return {"status": "keep", "vegetable": conditions["challenge"]["vegetable"]}

    recheck_plan = Tools.recheck_plan

    def recheck_with_challenge(self, menu_id, version, conditions, presence, **kwargs):
        result = recheck_plan(self, menu_id, version, conditions, presence, **kwargs)
        return {**result, "challenge_vegetable": conditions.get("challenge", {}).get("vegetable")}

    monkeypatch.setattr(Tools, "load_menu_context", load_menu_context)
    monkeypatch.setattr(Tools, "suggest_next_challenge", suggest_next_challenge, raising=False)
    monkeypatch.setattr(Tools, "recheck_plan", recheck_with_challenge)
    tools, runner, job = at_approval()
    assert job.pending["kind"] == "approve_plan"

    saved["vegetable"] = at_a9  # the parent saves a new vegetable during the wait
    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert tools.a8_calls[-1]["conditions"].get("challenge", {}).get("vegetable") == served
    assert job.result["challenge_vegetable"] == served


def test_data_reviewed_menu_reaches_approval_with_the_switch_on(monkeypatch, tmp_path, seed):
    """#375 review: a data-reviewed main chosen at A1 passes A8 and A9 (switch on)."""
    import copy

    from conftest import make_catalog
    from test_menu_list import REVIEW

    combos = copy.deepcopy(list(seed.combos))
    for combo in combos:
        combo["data_review"] = copy.deepcopy(REVIEW)
        combo["menu_class"] = {**(combo.get("menu_class") or {}), "course": "main"}
    catalog = make_catalog(tmp_path, combos)
    assert not catalog.published(("verified",))
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    tools = R3Tools(catalog, base_conditions(product_labels=all_labels(catalog)))

    runner, job = real_recheck(tools)
    assert job.pending["kind"] == "approve_plan"
    job = reply(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["challenge_vegetable"] == "브로콜리"


# --- #410: pantry grouping does not skip allergy and label checks -----------


def _through_pantry_tap(tools):
    """C001 -> photo -> one-tap '모두 있어요' for the grouped seasonings."""
    runner = GraphRunner(build_graph_a(tools, InMemorySaver()), "dinner_plan", InMemoryJobLedger())
    job = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    job = reply(runner, job, {"candidate_id": "C001"})
    job = reply(runner, job, {"image_id": "img-1"})
    assert job.pending["kind"] == "confirm_ingredients"
    by_id = {item["ingredient_id"]: item for item in job.pending["items"]}
    # Soy sauce is grouped under '모두 있어요' (pantry), not a photo target.
    assert (by_id["soy_sauce"]["source"], by_id["soy_sauce"]["pantry"]) == ("manual", True)
    items = [{"ingredient_id": iid, "present": True} for iid in by_id]
    return runner, reply(runner, job, {"items": items})


def test_pantry_soy_sauce_still_needs_its_label_at_a8(verified_catalog):
    labels = {k: v for k, v in all_labels(verified_catalog).items() if k != "soy_sauce"}
    # A family that avoids something (peanut is not in C001), so labels are still read (#424).
    conditions = base_conditions(allergies=["땅콩"], product_labels=labels)
    tools = R3Tools(verified_catalog, conditions)
    tools._products.pop("soy_sauce")

    _, job = _through_pantry_tap(tools)

    assert job.pending["kind"] == "resolve_ingredients"
    (item,) = job.pending["items"]
    assert item["ingredient_id"] == "soy_sauce"
    assert [check["type"] for check in item["checks"]] == ["label_unchecked"]
    # No product is chosen, so the parent cannot confirm the label here (#419).
    assert "label_checked_ok" not in item["allowed"]


def test_pantry_soy_sauce_is_checked_for_unknown_allergy_at_a8(verified_catalog):
    conditions = base_conditions(
        allergy_status="unknown", allergies=[], product_labels=all_labels(verified_catalog)
    )
    tools = R3Tools(verified_catalog, conditions)

    _, job = _through_pantry_tap(tools)

    assert job.pending["kind"] == "resolve_ingredients"
    soy = next(i for i in job.pending["items"] if i["ingredient_id"] == "soy_sauce")
    assert {check["type"] for check in soy["checks"]} == {"allergy_unknown"}
    assert "label_checked_ok" not in soy["allowed"]


def test_soy_allergy_drops_the_soy_sauce_menu_before_the_pantry_question(verified_catalog):
    conditions = base_conditions(allergies=["대두"], product_labels=all_labels(verified_catalog))
    tools = R3Tools(verified_catalog, conditions)
    runner = GraphRunner(build_graph_a(tools, InMemorySaver()), "dinner_plan", InMemoryJobLedger())

    job = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})

    # Known 대두 allergy: C001 (soy sauce, gochujang) never reaches the parent.
    assert job.pending is None
    assert (job.result["status"], job.result["reason"]) == ("held", "no_candidate")
    assert "allergen_hit" in job.result["details"]["rejected_codes"]
