"""Graph B (meal_record) through the registered builder, the runner and R3 records."""

import pytest
from graph_a_fakes import SOY, TOFU, menu, plan_ok, seen
from graph_a_fakes import Tools as DinnerPlanTools
from graph_a_fakes import reply as reply_a
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.graph_b import MAX_PLATE_PHOTOS, build_graph_b
from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, JobForbidden

HOUSEHOLD = "house-1"
PLAN = {
    "status": "approved",
    "plan_id": "plan-1",
    "menu": {"name": "두부 브로콜리 덮밥"},
    "challenge_vegetable": "브로콜리",
    "food_groups": ["곡류", "단백질", "채소"],
}
INPUT = {"child_id": "child-별님", "meal_date": "2026-12-01", "plan": PLAN}
CROP = {"x": 0.12, "y": 0.16, "width": 0.75, "height": 0.7}  # R1 plate_vision.md example


class Tools:
    """R6/R1 stand-ins. Each photo check result is taken in order."""

    def __init__(
        self,
        checks=None,
        plate_state="reduced",
        save_fails=False,
        revision=1,
        crop=CROP,
        challenge=None,
    ):
        self.checks = list(checks or [{"ok": True, "issues": [], "face_detected": False}])
        self.plate_state = plate_state
        self.save_fails = save_fails
        self.revision = revision
        self.crop = crop
        self.challenge = challenge
        self.calls: dict[str, list] = {}

    def _log(self, name, value):
        self.calls.setdefault(name, []).append(value)

    def check_plate_photo(self, image_id):
        self._log("check", image_id)
        check = self.checks.pop(0) if len(self.checks) > 1 else self.checks[0]
        if isinstance(check, Exception):
            raise check
        return check

    def enqueue_rejected_plate_cleanup(self, image_id):
        self._log("delete", image_id)
        return {"deleted": True}

    def read_plate_state(self, image_id, menu_name):
        self._log("vision", (image_id, menu_name))
        if isinstance(self.plate_state, Exception):
            raise self.plate_state
        return {"plate_state": self.plate_state, "calendar_crop": self.crop}

    def save_meal_record(
        self, record, job_id, *, photo_cleanup=None, rejected_photo_ids=frozenset()
    ):
        if self.save_fails:
            raise RuntimeError("db down")
        assert "revision" not in record
        saved = {**record, "revision": self.revision}
        self._log("save", (saved, job_id))
        self._log("cleanup", photo_cleanup)
        return saved

    def refresh_balance(self, household_id, child_id, meal_date):
        self._log("balance", (household_id, child_id, meal_date))
        return {"basis": "recorded_meals"}

    def load_current_challenge(self, meal_date):
        self._log("challenge", meal_date)
        if isinstance(self.challenge, Exception):
            raise self.challenge
        return self.challenge


def start(tools, inputs=None, ledger=None):
    graph = build_graph("meal_record", tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "meal_record", ledger or InMemoryJobLedger())
    return runner, runner.start("job-1", HOUSEHOLD, inputs or INPUT)


def reply(runner, job, value, role="parent"):
    return runner.resume(job.job_id, HOUSEHOLD, role, job.version, value, actor_id="u1")


def saved_record(tools):
    ((record, job_id),) = tools.calls["save"]
    assert job_id == "job-1"
    return record


def test_full_path_with_photo_and_taste():
    tools = Tools()
    runner, job = start(tools)
    assert job.pending == {"kind": "confirm_meal", "menu": {"name": "두부 브로콜리 덮밥"}}

    job = reply(runner, job, {"ate": True}, role="member")  # member may answer B1
    assert job.pending["kind"] == "submit_plate_image"
    assert job.pending["optional"] is True
    job = reply(runner, job, {"image_id": "plate-1"}, role="member")

    assert job.pending == {
        "kind": "confirm_taste",
        "vegetable": "브로콜리",
        "plate_state": "reduced",
    }
    job = reply(runner, job, {"tasted_knowingly": True})

    assert (job.status, job.result_status) == ("done", "approved")
    record = saved_record(tools)
    assert (record["status"], record["vegetable"], record["tasted_knowingly"]) == (
        "confirmed",
        "브로콜리",
        True,
    )
    assert record["food_groups"] == ["곡류", "단백질", "채소"]
    assert record["plate_image_id"] == "plate-1"
    assert "plate_image_id" not in job.result
    assert job.result["record_key"] == record["record_key"]
    assert job.result["balance"] == {"basis": "recorded_meals"}
    assert job.result["deadline_passed"] is False  # always present (R6 #126)
    assert "delete" not in tools.calls  # a passing photo is not rejected
    # After the record: R6 deletes the original and keeps the calendar crop (#126).
    assert tools.calls["cleanup"] == [{"plate-1": CROP}]  # crop from B4 (#153)


def test_not_eaten_skips_photo_and_taste():
    tools = Tools(revision=4)
    runner, job = start(tools)
    job = reply(runner, job, {"ate": False})

    assert (job.status, job.result_status) == ("done", "approved")
    record = saved_record(tools)
    assert (record["status"], record["vegetable"], record["tasted_knowingly"]) == (
        "not_eaten",
        None,
        None,
    )
    assert record["food_groups"] == []
    assert job.result["revision"] == record["revision"] == 4
    assert "check" not in tools.calls


def test_skipped_photo_goes_straight_to_taste():
    tools = Tools()
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert job.pending == {"kind": "confirm_taste", "vegetable": "브로콜리", "plate_state": None}
    assert "check" not in tools.calls


def test_no_challenge_vegetable_records_without_taste_question():
    tools = Tools()
    runner, job = start(tools, {**INPUT, "plan": {**PLAN, "challenge_vegetable": None}})
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert (job.status, job.result_status) == ("done", "approved")
    assert saved_record(tools)["tasted_knowingly"] is None


def test_plan_without_groups_or_vegetable_is_recorded_safely():
    # Graph A results lack these fields until R3 adds them (#87): eaten, no groups, no taste.
    plan = {
        key: value
        for key, value in PLAN.items()
        if key not in ("food_groups", "challenge_vegetable")
    }
    tools = Tools()
    runner, job = start(tools, {**INPUT, "plan": plan})
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert (job.status, job.result_status) == ("done", "approved")
    record = saved_record(tools)
    assert (record["status"], record["food_groups"], record["tasted_knowingly"]) == (
        "confirmed",
        [],
        None,
    )


def test_face_photo_is_deleted_and_never_reaches_vision():
    face = {"ok": True, "issues": [], "face_detected": True}
    ok = {"ok": True, "issues": [], "face_detected": False}
    tools = Tools(checks=[face, ok])
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "plate-face"})

    assert job.pending["kind"] == "submit_plate_image"
    assert job.pending["issues"] == ["face_detected"]
    assert tools.calls["delete"] == ["plate-face"]
    assert "vision" not in tools.calls

    job = reply(runner, job, {"image_id": "plate-2"})
    assert tools.calls["vision"] == [("plate-2", "두부 브로콜리 덮밥")]
    assert job.pending["kind"] == "confirm_taste"


@pytest.mark.parametrize(
    ("check", "issue"),
    [
        ({"ok": False, "issues": ["blur"], "face_detected": False}, "blur"),
        (RuntimeError("quality checker unavailable"), "check_failed"),
        ({"ok": True}, "check_failed"),
    ],
)
def test_retakes_are_capped_and_the_job_goes_on_without_a_photo(check, issue):
    tools = Tools(checks=[check])
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    for i in range(MAX_PLATE_PHOTOS):
        assert job.pending["kind"] == "submit_plate_image"
        if i:
            assert job.pending["issues"] == [issue]
        job = reply(runner, job, {"image_id": f"plate-{i}"})

    # Photos are optional: never held, the taste question still comes.
    assert job.pending == {"kind": "confirm_taste", "vegetable": "브로콜리", "plate_state": None}
    assert tools.calls["delete"] == ["plate-0", "plate-1", "plate-2"]
    assert "vision" not in tools.calls


def test_out_of_scope_photo_is_not_read_or_deleted():
    tools = Tools(checks=[PermissionError("wrong job")])
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "other-job-photo"})
    assert job.pending["kind"] == "submit_plate_image"
    assert job.pending["issues"] == ["check_failed"]
    assert "vision" not in tools.calls and "delete" not in tools.calls


@pytest.mark.parametrize("plate_state", ["unchanged", "reduced", "almost_none", "indeterminate"])
def test_r1_remaining_state_values_pass_through(plate_state):
    # R1 plate_vision.md values (2026-12-01, #153). Before, unchanged and
    # almost_none were silently turned into the fallback.
    tools = Tools(plate_state=plate_state)
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "plate-1"})

    assert job.pending["plate_state"] == plate_state
    job = reply(runner, job, {"tasted_knowingly": False})
    assert job.result["plate_state"] == plate_state


@pytest.mark.parametrize(
    "plate_state",
    [
        "as_is",  # old graph B names are no longer accepted (#153)
        "almost_gone",
        "unknown",
        "eaten_all",
        None,
        3,
        RuntimeError("vision unavailable"),
    ],
)
def test_unexpected_plate_state_becomes_indeterminate(plate_state):
    tools = Tools(plate_state=plate_state)
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "plate-1"})

    assert job.pending["plate_state"] == "indeterminate"
    job = reply(runner, job, {"tasted_knowingly": True})
    assert job.result_status == "approved"
    assert saved_record(tools)["tasted_knowingly"] is True


def test_member_cannot_confirm_taste():
    runner, job = start(Tools())
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    with pytest.raises(JobForbidden):
        reply(runner, job, {"tasted_knowingly": True}, role="member")


def test_save_failure_fails_the_job():
    ledger = InMemoryJobLedger()
    runner, job = start(Tools(save_fails=True), ledger=ledger)
    with pytest.raises(RuntimeError):
        reply(runner, job, {"ate": False})

    assert ledger.get("job-1").status == "failed"


@pytest.mark.parametrize(
    "inputs",
    [
        {**INPUT, "plan": {**PLAN, "status": "held"}},
        {**INPUT, "plan": {**PLAN, "status": "substitute", "accepted": False}},
        {**INPUT, "plan": {**PLAN, "status": "substitute"}},
        {**INPUT, "plan": {**PLAN, "status": "substitute", "accepted": True, "plan_id": ""}},
        {**INPUT, "plan": {**PLAN, "plan_id": ""}},
        {**INPUT, "child_id": ""},
        {key: value for key, value in INPUT.items() if key != "plan"},
    ],
)
def test_only_an_approved_plan_starts_graph_b(inputs):
    ledger = InMemoryJobLedger()
    with pytest.raises(ValueError):
        start(Tools(), inputs, ledger=ledger)

    assert ledger.get("job-1").status == "failed"


def test_requires_checkpointer():
    with pytest.raises(ValueError, match="checkpointer"):
        build_graph_b(Tools(), checkpointer=None)


def test_parent_approved_substitute_is_recorded_without_a_taste_question():
    tools = Tools()
    plan = {**PLAN, "status": "substitute", "accepted": True, "challenge_vegetable": None}
    runner, job = start(tools, {**INPUT, "plan": plan})
    assert job.pending["menu"] == plan["menu"]

    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert (job.status, job.result_status) == ("done", "approved")
    record = saved_record(tools)
    assert record["plan_id"] == plan["plan_id"]
    assert record["food_groups"] == plan["food_groups"]
    assert record["tasted_knowingly"] is None


def test_skipped_or_rejected_photo_is_not_finalized():
    tools = Tools(checks=[{"ok": False, "issues": ["too_dark"], "face_detected": False}])
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    for _ in range(MAX_PLATE_PHOTOS):
        job = reply(runner, job, {"image_id": "plate-bad"})
    job = reply(runner, job, {"tasted_knowingly": False})

    assert job.status == "done"
    assert tools.calls["cleanup"] == [{}]  # rejected photos were queued at B3


def test_dinner_plan_starts_then_hands_off_to_meal_record():
    served = {"name": "두부 브로콜리 조림", "challenge_vegetable": "브로콜리"}
    final = {**plan_ok(), **served, "food_groups": ["단백질", "채소"]}
    dinner_tools = DinnerPlanTools(
        menu([TOFU], [SOY]), results=[seen("tofu")], rechecks=[plan_ok(), final]
    )
    ledger = InMemoryJobLedger()
    checkpointer = InMemorySaver()
    dinner_graph = build_graph("dinner_plan", dinner_tools, checkpointer=checkpointer)
    runner_a = GraphRunner(dinner_graph, "dinner_plan", ledger)
    job_a = runner_a.start("dinner-job", HOUSEHOLD, {"meal_date": INPUT["meal_date"]})
    assert job_a.pending["kind"] == "choose_menu"
    job_a = reply_a(runner_a, job_a, {"candidate_id": "C001"})
    assert job_a.pending["kind"] == "submit_fridge_image"
    job_a = reply_a(runner_a, job_a, {"image_id": "img-1"})
    assert job_a.pending["kind"] == "confirm_ingredients"
    job_a = reply_a(runner_a, job_a, {"items": [{"ingredient_id": "soy_sauce", "present": True}]})
    assert job_a.pending["kind"] == "approve_plan"
    job_a = reply_a(runner_a, job_a, {"approved": True})
    assert (job_a.status, job_a.result_status) == ("done", "approved")
    assert "plan_id" not in job_a.result

    # Supply the plan_id that the approval store will generate (#101).
    meal_input = {**INPUT, "plan": {**job_a.result, "plan_id": "plan-9"}}
    tools = Tools()
    meal_graph = build_graph("meal_record", tools, checkpointer=checkpointer)
    runner = GraphRunner(meal_graph, "meal_record", ledger)
    job = runner.start("meal-job", HOUSEHOLD, meal_input)
    assert job.pending == {"kind": "confirm_meal", "menu": {"name": "두부 브로콜리 조림"}}
    job = reply(runner, job, {"ate": True}, role="member")
    assert job.pending["kind"] == "submit_plate_image"
    job = reply(runner, job, {"image_id": None})
    assert (job.pending["kind"], job.pending["vegetable"]) == ("confirm_taste", "브로콜리")
    job = reply(runner, job, {"tasted_knowingly": True})
    assert (job.status, job.result_status) == ("done", "approved")

    replay = runner.start("meal-job", HOUSEHOLD, meal_input)
    assert replay.result == job.result
    ((record, saved_job_id),) = tools.calls["save"]
    assert saved_job_id == "meal-job"
    assert (record["plan_id"], record["status"], record["tasted_knowingly"]) == (
        "plan-9",
        "confirmed",
        True,
    )
    assert (record["vegetable"], record["food_groups"]) == ("브로콜리", ["단백질", "채소"])


@pytest.mark.parametrize(
    "crop",
    [
        None,  # R1: target plate unclear
        {"x": 0.5, "y": 0, "width": 0.6, "height": 1},  # outside the photo
        {"x": 0, "y": 0, "width": 0, "height": 1},  # zero size
        {"x": True, "y": 0, "width": 1, "height": 1},  # bool is not a number
        {"x": float("nan"), "y": 0, "width": 1, "height": 1},
        {"x": 0, "y": 0, "width": 1},  # missing key
        {"x": 0, "y": 0, "width": 1, "height": 1, "extra": 1},
        [0, 0, 1, 1],
    ],
)
def test_missing_or_bad_crop_still_finalizes_without_a_calendar_image(crop):
    # R6 deletes the original without a calendar image (#152); a bad crop must not
    # reach R6's CalendarCrop, where it would fail and leave the original behind.
    tools = Tools(crop=crop)
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "plate-1"})
    job = reply(runner, job, {"tasted_knowingly": True})

    assert job.status == "done"
    assert tools.calls["cleanup"] == [{"plate-1": None}]


def test_crop_is_normalized_to_floats():
    tools = Tools(crop={"x": 0, "y": 0, "width": 1, "height": 1})
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "plate-1"})
    reply(runner, job, {"tasted_knowingly": False})

    (requests,) = tools.calls["cleanup"]
    crop = requests["plate-1"]
    assert crop == {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0}
    assert all(type(v) is float for v in crop.values())


def test_crop_of_a_rejected_retake_is_not_kept():
    # Only the photo that passed B3 is finalized, with its own crop.
    rejected = {"ok": False, "issues": ["too_dark"], "face_detected": False}
    passed = {"ok": True, "issues": [], "face_detected": False}
    tools = Tools(checks=[rejected, passed])
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "plate-bad"})
    job = reply(runner, job, {"image_id": "plate-2"})
    reply(runner, job, {"tasted_knowingly": True})

    assert tools.calls["cleanup"] == [{"plate-2": CROP}]
    assert tools.calls["delete"] == ["plate-bad"]


def test_vision_error_finalizes_without_crop():
    tools = Tools(plate_state=RuntimeError("vision down"))
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": "plate-1"})
    assert job.pending["plate_state"] == "indeterminate"
    reply(runner, job, {"tasted_knowingly": True})

    assert tools.calls["cleanup"] == [{"plate-1": None}]


# #452: the plan was approved before the household started its challenge.
LATE_PLAN = {
    **PLAN,
    "challenge_vegetable": None,
    "ingredients": [
        {"ingredient_id": "tofu", "name": "두부"},
        {"ingredient_id": "broccoli", "name": "브로콜리"},
    ],
}
LATE_INPUT = {**INPUT, "plan": LATE_PLAN}
BROCCOLI = {"vegetable": "브로콜리", "ingredient_id": "broccoli"}


def test_challenge_started_after_the_plan_asks_the_taste_when_the_menu_serves_it():
    tools = Tools(challenge=BROCCOLI)
    runner, job = start(tools, LATE_INPUT)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert job.pending == {"kind": "confirm_taste", "vegetable": "브로콜리", "plate_state": None}
    job = reply(runner, job, {"tasted_knowingly": True})
    record = saved_record(tools)
    assert (record["vegetable"], record["tasted_knowingly"]) == ("브로콜리", True)
    assert record["food_groups"] == PLAN["food_groups"]  # not changed by the late challenge
    assert tools.calls["challenge"] == [INPUT["meal_date"]]  # read once, after B1


@pytest.mark.parametrize(
    "challenge",
    [
        None,  # no challenge, or it starts after the dinner date (R6 Tool)
        {"vegetable": "당근", "ingredient_id": "carrot"},  # not in the approved menu
        {"vegetable": "브로콜리", "ingredient_id": ""},
        {"vegetable": "", "ingredient_id": "broccoli"},
        "브로콜리",
        RuntimeError("db down"),
    ],
)
def test_late_challenge_the_menu_does_not_serve_asks_no_taste(challenge):
    tools = Tools(challenge=challenge)
    runner, job = start(tools, LATE_INPUT)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert (job.status, job.result_status) == ("done", "approved")
    record = saved_record(tools)
    assert (record["vegetable"], record["tasted_knowingly"]) == (None, None)


def test_late_challenge_is_not_matched_without_approved_ingredients():
    tools = Tools(challenge=BROCCOLI)
    plan = {key: value for key, value in LATE_PLAN.items() if key != "ingredients"}
    runner, job = start(tools, {**INPUT, "plan": plan})
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert job.status == "done"
    assert saved_record(tools)["vegetable"] is None


def test_plan_vegetable_is_kept_and_the_challenge_is_not_read():
    tools = Tools(challenge={"vegetable": "당근", "ingredient_id": "carrot"})
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})

    assert job.pending["vegetable"] == "브로콜리"
    assert "challenge" not in tools.calls


def test_not_eaten_does_not_read_the_challenge():
    tools = Tools(challenge=BROCCOLI)
    runner, job = start(tools, LATE_INPUT)
    job = reply(runner, job, {"ate": False})

    assert saved_record(tools)["vegetable"] is None
    assert "challenge" not in tools.calls
