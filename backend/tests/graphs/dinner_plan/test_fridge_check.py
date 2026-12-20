import json
from dataclasses import dataclass, field
from io import BytesIO
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fridge_check_harness import build_fridge_check_graph
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.fridge_check import MAX_FRIDGE_ROUNDS, decide, to_r3_presence
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer

# Imported from where an R6 Tool raises it, not from the graph module.
from app.tools.errors import VisionUnavailable
from app.tools.images import fridge

HOUSEHOLD = "house-1"
TOFU = {"ingredient_id": "tofu", "name": "두부"}
EGG = {"ingredient_id": "egg", "name": "달걀"}
BROCCOLI = {"ingredient_id": "broccoli", "name": "브로콜리"}
NO_HINT = {"fridge_zone": None, "frame_region": None}
DRAWER = {"fridge_zone": "produce_drawer", "frame_region": None}


def result(ingredient_id, status, reason=None, hint=None):
    reasons = {
        "confirmed": "appearance_distinct",
        "uncertain": "partially_occluded",
        "not_seen": "no_visible_evidence",
    }
    return {
        "ingredient_id": ingredient_id,
        "status": status,
        "reason": reason or reasons[status],
        "evidence": "",
        "retake_hint": hint or dict(NO_HINT),
    }


def vision(*results, issues=()):
    return {
        "photo_quality": "ok",
        "photo_issues": list(issues),
        "ingredient_results": list(results),
    }


UNREADABLE = {"photo_quality": "unreadable", "photo_issues": [], "ingredient_results": []}
CROPPED = {"type": "cropped", "fridge_zone": None, "frame_region": "lower_right"}


@dataclass
class FakeFridgeTools:
    """Scripted R6/R1 tools; the last entry repeats."""

    visions: list = field(default_factory=list)
    quality: list = field(default_factory=lambda: [{"ok": True, "reason": None}])
    calls: list = field(default_factory=list)

    def check_photo_quality(self, image_id):
        idx = sum(1 for name, *_ in self.calls if name == "quality")
        self.calls.append(("quality", image_id))
        return self.quality[min(idx, len(self.quality) - 1)]

    def recognize_ingredients(self, image_id, required):
        idx = sum(1 for name, *_ in self.calls if name == "recognize")
        self.calls.append(("recognize", image_id, [item["ingredient_id"] for item in required]))
        out = self.visions[min(idx, len(self.visions) - 1)]
        if isinstance(out, Exception):
            raise out
        return out


def start(tools, required, **inputs):
    graph = build_fridge_check_graph(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    job = runner.start("job-1", HOUSEHOLD, {"required_ingredients": required, **inputs})
    return runner, job


def reply(runner, job, value, role="parent", actor_id="user-1"):
    return runner.resume(job.job_id, HOUSEHOLD, role, job.version, value, actor_id=actor_id)


def photo(runner, job, image_id="img"):
    assert job.pending["kind"] == "submit_fridge_image"
    return reply(runner, job, {"image_id": image_id})


# --- decide(): agreed priority (fridge_vision.md section 5, R2 proposal) ---

PENDING = [TOFU, EGG]


def test_decide_done_when_nothing_pending():
    assert decide([], vision(), None, 0) == {"action": "done"}


def test_decide_final_question_after_budget():
    out = decide(PENDING, vision(result("tofu", "uncertain", hint=DRAWER)), None, MAX_FRIDGE_ROUNDS)
    assert out == {"action": "ask", "final": True, "ingredient_ids": ["tofu", "egg"]}


@pytest.mark.parametrize(("vision_out", "reason"), [(UNREADABLE, "unreadable"), (None, "blurry")])
def test_decide_unreadable_or_bad_quality_retakes_full_frame(vision_out, reason):
    out = decide(PENDING, vision_out, "blurry" if vision_out is None else None, 0)
    assert out["action"] == "retake"
    assert out["target"] == {"fridge_zone": None, "frame_region": "full_frame"}
    assert out["reason"] == reason


def test_decide_hint_wins_over_photo_issue():
    # R6 proposal adopted in #40: a location hint is used before a photo issue.
    out = decide(
        PENDING, vision(result("tofu", "uncertain", hint=DRAWER), issues=[CROPPED]), None, 0
    )
    assert out == {"action": "retake", "target": DRAWER, "reason": "partially_occluded"}


def test_decide_photo_issue_retakes_issue_area():
    out = decide(
        PENDING,
        vision(result("tofu", "not_seen"), result("egg", "confirmed"), issues=[CROPPED]),
        None,
        0,
    )
    assert out == {
        "action": "retake",
        "target": {"fridge_zone": None, "frame_region": "lower_right"},
        "reason": "cropped",
    }


@pytest.mark.parametrize("status", ["not_seen", "uncertain"])
def test_decide_defaults_to_question_without_hint_or_issue(status):
    out = decide([TOFU], vision(result("tofu", status)), None, 0)
    assert out == {"action": "ask", "final": False, "ingredient_ids": ["tofu"]}


def test_decide_missing_result_counts_as_not_seen():
    out = decide([TOFU], vision(issues=[CROPPED]), None, 0)
    assert out["action"] == "retake"


# --- graph runs through the job runner ---


def test_all_confirmed_ends_without_question():
    tools = FakeFridgeTools(
        visions=[vision(result("tofu", "confirmed"), result("egg", "confirmed"))]
    )
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["presence"] == {"tofu": True, "egg": True}
    assert job.result["confirmation_budget_exhausted"] is False


def test_not_seen_is_asked_and_parent_settles_it():
    tools = FakeFridgeTools(
        visions=[vision(result("tofu", "not_seen"), result("egg", "confirmed"))]
    )
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
    assert job.pending == {
        "kind": "confirm_ingredients",
        "final": False,
        "items": [
            {
                "ingredient_id": "tofu",
                "name": "두부",
                "source": "photo",
                "pantry": False,
                "status": "not_seen",
                "retake_hint": NO_HINT,
            }
        ],
    }
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": False}]})
    assert job.result["presence"] == {"tofu": False, "egg": True}
    # The parent's answer replaces the Vision reason (R3 rejects false + Vision code).
    assert job.result["presence_reason"]["tofu"] == "parent_no"
    (check,) = job.result["ingredient_checks"]
    assert check["ingredient_id"] == "tofu" and check["present"] is False
    assert check["vision_reason"] == "no_visible_evidence"
    assert check["confirmed_by"] == {"role": "parent", "id": "user-1"}


def test_worker_photo_adapter_leaves_unseen_food_for_the_parent(monkeypatch, tmp_path):
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_MODEL", "fixture-vision")
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_POLICY_VERSION", "fixture-consent")
    key_file = tmp_path / "openai_api_key"
    key_file.write_text("fixture-key\n")
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_KEY_FILE", str(key_file))
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "fixture-bucket")
    tools = fridge.FridgePhotoTools(str(uuid4()))
    monkeypatch.setattr(tools, "_authorized_key", lambda _: "fixture-key")
    storage = Mock()
    storage.get_object.return_value = {"Body": BytesIO(b"image")}
    monkeypatch.setattr(fridge, "photo_s3_client", lambda: storage)
    monkeypatch.setattr(fridge, "inspect_image", lambda *_args, **_kwargs: b"checked-jpeg")

    def provider(payload, _):
        photo_id = json.loads(payload["input"][0]["content"][0]["text"])["photo_id"]
        return json.dumps(
            {
                "photo_id": photo_id,
                **vision(result("tofu", "not_seen"), result("egg", "confirmed")),
            }
        )

    monkeypatch.setattr("app.tools.fridge_vision._response_text", provider)
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job, str(uuid4()))

    assert job.pending["kind"] == "confirm_ingredients"
    assert [(item["ingredient_id"], item["status"]) for item in job.pending["items"]] == [
        ("tofu", "not_seen"),
    ]
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": True}]})
    assert job.result["presence"] == {"tofu": True, "egg": True}


def test_without_keeps_presence_unknown_and_is_handed_to_r3():
    tools = FakeFridgeTools(visions=[vision(result("tofu", "not_seen"))])
    runner, job = start(tools, [TOFU])
    job = photo(runner, job)
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "without": True}]})
    # Never stored as absent: R3 drops menus using it and keeps it off shopping.
    assert job.result["presence"] == {"tofu": None}
    assert job.result["without_ingredient_ids"] == ["tofu"]


def test_hint_retake_then_final_batch_question():
    blocked = vision(result("tofu", "uncertain", hint=DRAWER), result("egg", "confirmed"))
    tools = FakeFridgeTools(visions=[blocked])
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job, "img-0")
    for attempt in range(1, MAX_FRIDGE_ROUNDS + 1):
        assert job.pending["kind"] == "submit_fridge_image"
        assert job.pending["retake_target"] == DRAWER
        assert job.pending["retake_count"] == attempt
        assert [item["ingredient_id"] for item in job.pending["required"]] == ["tofu"]
        job = photo(runner, job, f"img-{attempt}")
    # Budget used: one final batch question, outside the budget.
    assert job.pending["kind"] == "confirm_ingredients"
    assert job.pending["final"] is True
    assert job.pending["items"][0]["retake_hint"] == DRAWER  # used by the "모르겠어요" guide
    job = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": True}]})
    assert job.result["presence"] == {"tofu": True, "egg": True}
    assert job.result["confirmation_budget_exhausted"] is True
    # Confirmed egg is not sent to Vision again.
    assert [c[2] for c in tools.calls if c[0] == "recognize"][1:] == [["tofu"]] * MAX_FRIDGE_ROUNDS


def test_unreadable_until_budget_asks_every_required_ingredient():
    tools = FakeFridgeTools(visions=[UNREADABLE])
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)
    for _ in range(MAX_FRIDGE_ROUNDS):
        assert job.pending["retake_target"] == {"fridge_zone": None, "frame_region": "full_frame"}
        job = photo(runner, job)
    assert job.pending["kind"] == "confirm_ingredients"
    assert [item["ingredient_id"] for item in job.pending["items"]] == ["tofu", "egg"]
    assert all(item["status"] is None for item in job.pending["items"])


def test_quality_failure_retakes_without_calling_vision():
    tools = FakeFridgeTools(
        visions=[vision(result("tofu", "confirmed"))],
        quality=[{"ok": False, "reason": "dark"}, {"ok": True, "reason": None}],
    )
    runner, job = start(tools, [TOFU])
    job = photo(runner, job)
    assert job.pending["reason"] == "dark"
    assert not any(c[0] == "recognize" for c in tools.calls)
    job = photo(runner, job)
    assert job.result["presence"] == {"tofu": True}


def test_vision_failure_after_retry_asks_the_parent_without_a_retake():
    """#244: a retake cannot fix a Vision outage, so ask once now (final, not counted)."""
    tools = FakeFridgeTools(
        visions=[VisionUnavailable("schema"), vision(result("tofu", "confirmed"))]
    )
    runner, job = start(tools, [TOFU, EGG])
    job = photo(runner, job)

    assert job.pending["kind"] == "confirm_ingredients"
    assert job.pending["final"] is True
    assert job.pending["reason"] == "vision_unavailable"
    assert [item["ingredient_id"] for item in job.pending["items"]] == ["tofu", "egg"]
    assert all(item["status"] is None for item in job.pending["items"])  # nothing seen
    job = reply(
        runner,
        job,
        {
            "items": [
                {"ingredient_id": "tofu", "present": True},
                {"ingredient_id": "egg", "present": False},
            ]
        },
    )
    assert job.result["presence"] == {"tofu": True, "egg": False}
    assert sum(1 for c in tools.calls if c[0] == "recognize") == 1  # no second photo


def test_vision_unavailable_from_the_quality_check_skips_vision_and_retakes():
    tools = FakeFridgeTools(quality=[{"ok": False, "reason": "vision_unavailable"}])
    runner, job = start(tools, [TOFU])
    job = photo(runner, job)

    assert (job.pending["kind"], job.pending["reason"]) == (
        "confirm_ingredients",
        "vision_unavailable",
    )
    assert not any(c[0] == "recognize" for c in tools.calls)


def test_missing_photo_gets_one_retake_then_the_final_question():
    tools = FakeFridgeTools(quality=[{"ok": False, "reason": "photo_unavailable"}])
    runner, job = start(tools, [TOFU])
    job = photo(runner, job)
    assert (job.pending["kind"], job.pending["reason"]) == (
        "submit_fridge_image",
        "photo_unavailable",
    )
    assert job.pending["retake_count"] == 1

    job = photo(runner, job)

    assert job.pending["kind"] == "confirm_ingredients"
    assert (job.pending["final"], job.pending["reason"]) == (True, "photo_unavailable")


def test_ordinary_questions_carry_no_reason():
    tools = FakeFridgeTools(visions=[vision(result("tofu", "not_seen"))])
    runner, job = start(tools, [TOFU])
    job = photo(runner, job)
    assert job.pending["kind"] == "confirm_ingredients"
    assert "reason" not in job.pending


def test_outage_after_the_budget_still_tells_the_reason():
    """#245 R6 review: two blurry retakes, then Vision is down on the third photo."""
    tools = FakeFridgeTools(
        quality=[
            {"ok": False, "reason": "blurry"},
            {"ok": False, "reason": "blurry"},
            {"ok": False, "reason": "vision_unavailable"},
        ]
    )
    runner, job = start(tools, [TOFU])
    for retake in range(1, MAX_FRIDGE_ROUNDS + 1):
        job = photo(runner, job)
        assert (job.pending["kind"], job.pending["retake_count"]) == ("submit_fridge_image", retake)
    job = photo(runner, job)

    assert job.pending["kind"] == "confirm_ingredients"
    assert (job.pending["final"], job.pending["reason"]) == (True, "vision_unavailable")


@pytest.mark.parametrize(
    ("reason", "carried"),
    [("vision_unavailable", True), ("photo_unavailable", True), ("blurry", False)],
)
def test_decide_budget_question_keeps_only_unfixable_reasons(reason, carried):
    out = decide(PENDING, None, reason, MAX_FRIDGE_ROUNDS)
    assert (out["action"], out["final"]) == ("ask", True)
    assert out.get("reason") == (reason if carried else None)


@pytest.mark.parametrize(
    ("reason", "rounds", "expected"),
    [
        ("vision_unavailable", 0, "ask"),
        ("photo_unavailable", 0, "retake"),
        ("photo_unavailable", 1, "ask"),
        ("blurry", 1, "retake"),  # a parent can fix a photo problem: budget applies
    ],
)
def test_decide_unfixable_failures_do_not_spend_the_budget(reason, rounds, expected):
    out = decide(PENDING, None, reason, rounds, manual=[BROCCOLI])
    assert out["action"] == expected
    if expected == "ask":
        assert out == {
            "action": "ask",
            "final": True,
            "ingredient_ids": ["tofu", "egg", "broccoli"],
            "reason": reason,
        }


def test_recheck_after_alternative_asks_only_new_ingredients():
    # After A7 (R3): reuse settled ingredients, ask the rest, no new photo.
    tools = FakeFridgeTools()
    runner, job = start(
        tools,
        [EGG, BROCCOLI],
        fridge_entry="confirm",
        presence={"tofu": False, "egg": True},
    )
    assert job.pending["kind"] == "confirm_ingredients"
    assert job.pending["final"] is True
    assert [item["ingredient_id"] for item in job.pending["items"]] == ["broccoli"]
    job = reply(runner, job, {"items": [{"ingredient_id": "broccoli", "present": True}]})
    assert job.result["presence"] == {"tofu": False, "egg": True, "broccoli": True}
    assert tools.calls == []


@pytest.mark.parametrize("entry", ["confirm", "photo"])
def test_used_budget_is_enforced_on_reentry(entry):
    # CodeRabbit #42: a later visit must not ask or photograph again.
    tools = FakeFridgeTools()
    runner, job = start(
        tools,
        [EGG, BROCCOLI],
        fridge_entry=entry,
        presence={"egg": True},
        final_confirm_used=True,
    )
    assert (job.status, job.result_status) == ("done", "held")
    assert job.pending is None
    assert tools.calls == []
    assert job.result["presence"] == {"egg": True, "broccoli": None}  # never "absent"
    assert job.result["unresolved_ingredient_ids"] == ["broccoli"]
    assert job.result["confirmation_budget_exhausted"] is True


def test_settled_run_has_no_unresolved_ingredients():
    tools = FakeFridgeTools(visions=[vision(result("tofu", "confirmed"))])
    runner, job = start(tools, [TOFU])
    job = photo(runner, job)
    assert job.result["unresolved_ingredient_ids"] == []


def test_recheck_with_nothing_new_ends_at_once():
    runner, job = start(FakeFridgeTools(), [EGG], fridge_entry="confirm", presence={"egg": True})
    assert (job.status, job.result_status) == ("done", "held")


@pytest.mark.parametrize(
    "bad",
    [
        {"items": []},
        {"items": [{"ingredient_id": "tofu"}]},
        {"items": [{"ingredient_id": "tofu", "present": None}]},
        {"items": [{"ingredient_id": "tofu", "present": "yes"}]},
        {"items": [{"ingredient_id": "tofu", "without": False}]},
        {"items": [{"ingredient_id": "tofu", "present": True, "without": True}]},
        {"items": [{"ingredient_id": "tofu", "present": True}] * 2},
        {"items": [{"ingredient_id": "egg", "present": True}]},
        {
            "items": [
                {"ingredient_id": "tofu", "present": True},
                {"ingredient_id": "egg", "present": True},
            ]
        },
        {"items": "tofu"},
    ],
)
def test_invalid_ingredient_answers_are_rejected(bad):
    runner, job = start(FakeFridgeTools(visions=[vision(result("tofu", "not_seen"))]), [TOFU])
    job = photo(runner, job)
    with pytest.raises(InvalidAnswer):
        reply(runner, job, bad)
    # Rejected before the claim: the same version still accepts a valid answer.
    done = reply(runner, job, {"items": [{"ingredient_id": "tofu", "present": True}]})
    assert done.result["presence"] == {"tofu": True}


@pytest.mark.parametrize("actor_id", [None, " "])
def test_ingredient_answer_requires_confirmer(actor_id):
    runner, job = start(FakeFridgeTools(visions=[vision(result("tofu", "not_seen"))]), [TOFU])
    job = photo(runner, job)
    with pytest.raises(InvalidAnswer, match="confirmer ID"):
        reply(
            runner, job, {"items": [{"ingredient_id": "tofu", "present": True}]}, actor_id=actor_id
        )


def test_r3_handoff_shape():
    state = {
        "presence": {"tofu": None, "egg": True},
        "presence_reason": {"tofu": "no_visible_evidence"},
        "without_ingredient_ids": ["tofu"],
        "final_confirm_used": True,
    }
    assert to_r3_presence(state) == {
        "presence": {"tofu": None, "egg": True},
        "presence_reason": {"tofu": "no_visible_evidence"},
        "without_ingredient_ids": ["tofu"],
        "confirmation_budget_exhausted": True,
    }
