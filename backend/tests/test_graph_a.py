"""Graph A, A4 -> A5-A6: photo targets, manual one-tap items and the next step."""

from conftest import base_conditions
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_a import NOT_BUILT, build_graph_a
from app.graphs.runner import GraphRunner, InMemoryJobLedger
from app.r3.menu_tools import _presence_index

HOUSEHOLD = "house-1"
TOFU = {"ingredient_id": "tofu", "name": "두부"}
SOY = {"ingredient_id": "soy_sauce", "name": "간장"}
SALT = {"ingredient_id": "salt", "name": "소금"}
NO_HINT = {"fridge_zone": None, "frame_region": None}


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

    def __init__(self, candidate, results=None):
        self.candidate = candidate
        self.results = results or []
        self.vision_requests: list[list[str]] = []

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

    assert job.result["reason"] == NOT_BUILT
    assert job.result["next_step"] == "A8"
    assert job.result["presence"] == {"tofu": True, "soy_sauce": True, "salt": True}
    assert job.result["presence_reason"]["soy_sauce"] == "parent_yes"
    assert job.result["presence_reason"]["tofu"] == "appearance_distinct"
    assert job.result["confirmation_budget_exhausted"] is False
    assert job.result["unresolved_ingredient_ids"] == []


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

    assert job.result["presence_reason"]["soy_sauce"] == "parent_no"
    assert job.result["next_step"] == "A7"


def test_missing_or_without_ingredient_goes_to_alternatives():
    tools = Tools(menu([TOFU], []), results=[seen("tofu", "not_seen")])
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})

    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "without": True}]})

    assert job.result["next_step"] == "A7"
    assert job.result["without_ingredient_ids"] == ["tofu"]
    assert job.result["presence"]["tofu"] is None
    # "without" is not unresolved: it is a choice, so A8 entry is decided by A7.
    assert job.result["unresolved_ingredient_ids"] == []


def test_parent_answers_hand_off_reasons_r3_accepts():
    # Vision misses tofu and egg; the parent says tofu is absent and egg present,
    # and the seasoning is present. R3 rejects a reason that does not match.
    egg = {"ingredient_id": "egg", "name": "달걀"}
    tools = Tools(
        menu([TOFU, egg], [SOY]),
        results=[seen("tofu", "not_seen"), seen("egg", "not_seen")],
    )
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    items = [
        {"ingredient_id": "tofu", "present": False},
        {"ingredient_id": "egg", "present": True},
        {"ingredient_id": "soy_sauce", "present": True},
    ]
    job = reply(runner, job, {"items": items})

    rows = [
        {
            "ingredient_id": iid,
            "present": value,
            "presence_reason": job.result["presence_reason"].get(iid),
        }
        for iid, value in job.result["presence"].items()
    ]
    checked = _presence_index(rows)  # raises ValueError on a mismatched reason
    assert checked["tofu"] == (False, "parent_no")
    assert checked["egg"] == (True, "parent_yes")
    vision = {c["ingredient_id"]: c.get("vision_reason") for c in job.result["ingredient_checks"]}
    assert vision["tofu"] == "no_visible_evidence"


def test_graph_a_never_reports_approved_before_a9():
    tools = Tools(menu([TOFU], []), results=[seen("tofu")])
    runner, job = choose(tools)

    job = reply(runner, job, {"image_id": "img-1"})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["next_step"] == "A8"
    assert job.result["selected_menu"] == {"menu_id": "C001", "version": 3}
