import json

import cv2
import numpy as np
import pytest

from app.tools import fridge_video_inventory_agent as agent
from app.tools.errors import InvalidVisionResponse

INVENTORY = agent.Inventory.model_validate(
    {
        "items": [
            {
                "ingredient_id": "egg",
                "name": "달걀",
                "aliases": ["계란"],
                "quantity": 4,
                "unit": "개",
            },
            {"ingredient_id": "milk", "name": "우유", "quantity": 900, "unit": "ml"},
            {"ingredient_id": "tofu", "name": "두부", "quantity": 300, "unit": "g"},
        ]
    }
)


def event(**overrides):
    row = {
        "time_seconds": 1.0,
        "direction": "in",
        "ingredient_id": "egg",
        "new_item_name": None,
        "is_food": True,
        "quantity": 2,
        "unit": "개",
        "quantity_source": "counted",
        "all_units_visible": True,
        "evidence": "달걀 2개를 문 선반에 넣음",
    }
    return {**row, **overrides}


def parsed(*events):
    return agent.parse_events(json.dumps({"events": list(events)}), INVENTORY, duration=3.0)


@pytest.fixture
def clip(tmp_path):
    path = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (640, 480))
    for index in range(60):
        frame = np.full((480, 640, 3), 120, dtype=np.uint8)
        cv2.putText(frame, str(index), (50, 200), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 5)
        writer.write(frame)
    writer.release()
    return path


def test_in_and_out_events_update_stock_with_tool_math():
    added = agent.apply_events(INVENTORY, parsed(event()), "hash-in")
    after_in = agent.Inventory.model_validate(added["proposed_inventory"])
    removed = agent.apply_events(after_in, parsed(event(direction="out", quantity=1)), "hash-out")

    assert added["ready"][0]["stock_after"] == 6
    assert removed["ready"][0]["stock_after"] == 5
    assert removed["needs_parent_review"] == []
    assert INVENTORY.items[0].quantity == 4  # the input inventory is not mutated


@pytest.mark.parametrize("removed", [1, 2])
def test_counts_one_or_two_visible_eggs_leaving_the_fridge(removed):
    proposal = agent.apply_events(
        INVENTORY, parsed(event(direction="out", quantity=removed)), f"eggs-out-{removed}"
    )
    assert proposal["ready"][0]["stock_after"] == 4 - removed


def test_video_linked_to_recipe_receipt_does_not_count_a_return_or_a_second_use():
    events = agent.parse_events(
        json.dumps(
            {
                "events": [
                    event(direction="out", quantity=1),
                    event(
                        direction="in",
                        quantity=1,
                        time_seconds=2.5,
                        return_match="tracked_units",
                    ),
                ]
            }
        ),
        INVENTORY,
        duration=3.0,
        recipe_used_ids=frozenset({"egg"}),
    )
    proposal = agent.apply_events(INVENTORY, events, "recipe-return")
    assert proposal["ready"] == []
    assert proposal["proposed_inventory"]["items"][0]["quantity"] == 4
    assert len(proposal["needs_parent_review"]) == 1
    assert all(
        "possible_recipe_use_or_return" in row["review_reasons"]
        for row in proposal["needs_parent_review"]
    )


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"direction": "uncertain"}, "direction_uncertain"),
        ({"quantity": None, "unit": None, "quantity_source": "unknown"}, "quantity_unknown"),
        ({"direction": "out", "quantity": 5}, "exceeds_stock"),
        ({"direction": "out", "quantity": 4}, "would_empty_stock"),
        ({"unit": "팩"}, "unit_mismatch"),
        ({"ingredient_id": None, "new_item_name": "냉동 만두"}, "new_item"),
        ({"is_food": False}, "not_food"),
        ({"quantity": 300, "unit": "g", "quantity_source": "counted"}, "weight_not_countable"),
        ({"all_units_visible": False}, "partial_count"),
        ({"quantity": 30}, "large_count"),
        ({"quantity": 1.5}, "non_integer_count"),
        (
            {
                "direction": "out",
                "ingredient_id": "milk",
                "quantity": 200,
                "unit": "ml",
                "quantity_source": "label_printed",
            },
            "label_amount_on_removal",
        ),
    ],
)
def test_unclear_events_go_to_parent_review_without_changing_stock(overrides, reason):
    proposal = agent.apply_events(INVENTORY, parsed(event(**overrides)), "hash-2")

    assert proposal["ready"] == []
    assert reason in proposal["needs_parent_review"][0]["review_reasons"]
    assert proposal["proposed_inventory"]["items"][0]["quantity"] == 4


def test_same_ingredient_without_identity_evidence_asks_once():
    proposal = agent.apply_events(
        INVENTORY,
        parsed(event(time_seconds=0.5, direction="out", quantity=1), event(time_seconds=2.0)),
        "hash-3",
    )

    assert proposal["ready"] == []
    (review,) = proposal["needs_parent_review"]
    assert "return_match_unconfirmed" in review["review_reasons"]
    assert review["review_prompt"]
    assert proposal["proposed_inventory"]["items"][0]["quantity"] == 4


def test_tracked_eggs_return_uses_net_count_and_is_applied_once():
    events = parsed(
        event(direction="out", time_seconds=0.5, quantity=2),
        event(time_seconds=2.0, quantity=1, return_match="tracked_units"),
    )
    proposal = agent.apply_events(INVENTORY, events, "egg-return")
    (change,) = proposal["ready"]
    assert (change["stock_before"], change["quantity"], change["stock_after"]) == (4, 1, 3)
    assert change["return_observations"]["returned"]["quantity"] == 1
    assert proposal["needs_parent_review"] == []
    report = {"status": "ok", "events": events, "video_sha256": "egg-return", "proposal": proposal}
    stored, results = agent.apply_saved_proposal(INVENTORY, [report, report])
    assert [result["status"] for result in results] == ["proposal", "already_applied"]
    assert stored.items[0].quantity == 3


@pytest.mark.parametrize(
    ("removed", "returned", "reason"),
    [(2, 3, "return_exceeds_removal"), (5, 4, "exceeds_stock")],
)
def test_return_does_not_hide_an_invalid_gross_movement(removed, returned, reason):
    events = parsed(
        event(direction="out", time_seconds=0.5, quantity=removed),
        event(time_seconds=2.0, quantity=returned, return_match="tracked_units"),
    )
    proposal = agent.apply_events(INVENTORY, events, "invalid-return")
    (review,) = proposal["needs_parent_review"]
    assert reason in review["review_reasons"]
    assert proposal["ready"] == []


def test_partial_tofu_from_printed_label_stays_unmeasured():
    events = parsed(
        event(
            ingredient_id="tofu",
            direction="out",
            time_seconds=0.5,
            quantity=300,
            unit="g",
            quantity_source="label_printed",
        ),
        event(
            ingredient_id="tofu",
            time_seconds=2.0,
            quantity=None,
            unit=None,
            quantity_source="unknown",
            return_match="same_opened_package",
            remaining_hint="half",
        ),
    )
    proposal = agent.apply_events(INVENTORY, events, "tofu-half")
    (review,) = proposal["needs_parent_review"]
    assert review["remaining_hint"] == "half"
    assert review["quantity"] is None
    assert "반 정도" in review["review_prompt"]
    assert proposal["ready"] == []
    assert proposal["proposed_inventory"]["items"][2]["quantity"] == 300


@pytest.mark.parametrize("match", ["same_opened_package", "visible_transfer"])
def test_tofu_can_use_two_scale_readings_after_matching_the_contents(match):
    before = event(
        ingredient_id="tofu",
        direction="out",
        quantity=300,
        unit="g",
        quantity_source="scale_reading",
    )
    returned = {
        **before,
        "direction": "in",
        "time_seconds": 2.5,
        "quantity": 150,
        "return_match": match,
    }
    proposal = agent.apply_events(INVENTORY, parsed(before, returned), "measured-tofu")
    (change,) = proposal["ready"]
    assert (change["quantity"], change["stock_after"]) == (150, 150)
    single = agent.apply_events(INVENTORY, parsed(returned), "single-measurement")
    assert single["ready"] == []
    assert "scale_reading_requires_pair" in single["needs_parent_review"][0]["review_reasons"]


def test_unidentified_container_holds_prior_removals_with_recent_candidates_first():
    container = event(
        time_seconds=2,
        ingredient_id=None,
        quantity=None,
        unit=None,
        quantity_source="unknown",
        is_food=False,
        all_units_visible=False,
        contents_unidentified=True,
    )
    events = parsed(
        event(direction="out", time_seconds=0.2),
        event(direction="out", time_seconds=1.0, ingredient_id="tofu", quantity=1, unit="팩"),
        container,
        event(direction="out", time_seconds=2.5, quantity=1),
    )
    proposal = agent.apply_events(INVENTORY, events, "opaque-return")
    (review,) = proposal["needs_parent_review"]
    assert [row["ingredient_id"] for row in review["possible_removals"]] == ["tofu", "egg"]
    assert review["candidate_ingredient_ids"] == ["tofu", "egg"]
    assert "container_contents_unidentified" in review["review_reasons"]
    assert review["review_prompt"] == "다시 넣은 그릇에 어떤 재료가 얼마나 남았나요?"
    (ready,) = proposal["ready"]
    assert ready["time_seconds"] == 2.5
    assert ready["stock_before"] == 4


def test_prepared_food_and_unmatched_opaque_containers_do_not_create_stock_reviews():
    events = parsed(
        event(direction="out", ingredient_id="tofu", is_prepared_dish=True),
        event(ingredient_id="tofu", is_prepared_dish=True),
        event(
            time_seconds=2.5,
            ingredient_id=None,
            quantity=None,
            unit=None,
            quantity_source="unknown",
            is_food=False,
            contents_unidentified=True,
        ),
    )
    assert events == []


@pytest.mark.parametrize("later_removal", [False, True])
def test_duplicate_opaque_container_needs_an_earlier_removal(later_removal):
    container = event(
        time_seconds=2,
        ingredient_id=None,
        quantity=None,
        unit=None,
        quantity_source="unknown",
        is_food=False,
        all_units_visible=False,
        contents_unidentified=True,
    )
    observations = [container, {**container, "time_seconds": 2.4}]
    if later_removal:
        observations.append(event(direction="out", time_seconds=3))

    proposal = agent.apply_events(INVENTORY, parsed(*observations), "unmatched-opaque-return")
    assert proposal["needs_parent_review"] == []
    assert len(proposal["ready"]) == int(later_removal)


def test_duplicate_opaque_container_remains_in_review():
    container = event(
        time_seconds=2,
        ingredient_id=None,
        quantity=None,
        unit=None,
        quantity_source="unknown",
        is_food=False,
        all_units_visible=False,
        contents_unidentified=True,
    )
    events = parsed(
        event(direction="out", time_seconds=0.2),
        container,
        {**container, "time_seconds": 2.4},
    )
    proposal = agent.apply_events(INVENTORY, events, "duplicate-opaque-return")
    assert proposal["ready"] == []
    first, duplicate = proposal["needs_parent_review"]
    assert first["candidate_ingredient_ids"] == ["egg"]
    assert "possible_duplicate" in duplicate["review_reasons"]
    assert "candidate_ingredient_ids" not in duplicate


def test_added_same_ingredient_cannot_bypass_an_ambiguous_return():
    events = parsed(
        event(direction="out", time_seconds=0.1),
        event(time_seconds=1.3, quantity=1, return_match="tracked_units"),
        event(time_seconds=2.6, quantity=1),
    )
    proposal = agent.apply_events(INVENTORY, events, "multiple-movements")
    assert proposal["ready"] == []
    assert all(
        "conflicting_directions" in row["review_reasons"] for row in proposal["needs_parent_review"]
    )


def test_same_movement_reported_twice_is_applied_once():
    proposal = agent.apply_events(
        INVENTORY, parsed(event(time_seconds=1.0), event(time_seconds=1.4)), "hash-4"
    )

    assert [row["stock_after"] for row in proposal["ready"]] == [6]
    assert proposal["needs_parent_review"][0]["review_reasons"] == ["possible_duplicate"]


def test_alias_name_maps_to_known_item():
    (row,) = parsed(event(ingredient_id=None, new_item_name="계 란"))

    assert row["ingredient_id"] == "egg"
    assert row["new_item_name"] is None


def test_same_video_is_applied_once():
    first = agent.apply_events(INVENTORY, parsed(event()), "same-hash")
    again = agent.apply_events(
        agent.Inventory.model_validate(first["proposed_inventory"]), parsed(event()), "same-hash"
    )

    assert again["status"] == "already_applied"
    assert again["proposed_inventory"]["items"][0]["quantity"] == 6


def test_schema_violation_rejects_the_response():
    with pytest.raises(InvalidVisionResponse):
        agent.parse_events(json.dumps({"events": [{"direction": "in"}]}), INVENTORY, 3.0)


def test_schema_has_no_constructs_gemini_rejected():
    schema = json.dumps(agent.event_schema(["egg"]))

    assert "maxItems" not in schema and "$defs" not in schema and "title" not in schema


def test_face_that_survives_masking_is_withheld(clip):
    samples, _, _ = agent.sample_video(
        clip, detector=lambda _: [(10, 10, 50, 50)], face_policy="mask"
    )

    assert {status for _, _, status in samples} == {"FACE_BLOCKED"}
    assert all(jpeg is None for _, jpeg, _ in samples)


def test_mask_policy_never_calls_the_model(clip):
    calls = []

    with pytest.raises(ValueError, match="local only"):
        agent.analyze_video(
            clip,
            INVENTORY,
            api_key="key",
            detector=lambda _: [],
            face_policy="mask",
            send=lambda *a, **k: calls.append(1),
        )
    assert calls == []


def test_face_frame_is_not_sent_and_the_rest_reaches_the_model(clip):
    seen = {"count": 0}

    def detector(frame):
        seen["count"] += 1
        return [(100, 100, 80, 80)] if seen["count"] == 1 else []

    sent = {}

    def send(payload, **kwargs):
        sent["payload"] = payload
        return json.dumps({"events": [event()]}), {"promptTokenCount": 10}

    report = agent.analyze_video(clip, INVENTORY, api_key="key", detector=detector, send=send)

    assert report["status"] == "ok"
    assert report["sample_fps"] == 24
    assert report["frame_status_counts"]["FACE_DETECTED"] == 1
    part = sent["payload"]["contents"][0]["parts"][0]
    assert part["inlineData"]["mimeType"] == "video/mp4"
    assert part["videoMetadata"] == {"fps": 24}
    assert report["proposal"]["ready"][0]["stock_after"] == 6


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_quantity_holds_only_that_event(value):
    good = json.dumps(
        event(
            time_seconds=0.5,
            ingredient_id="milk",
            quantity=200,
            unit="ml",
            quantity_source="label_printed",
        )
    )
    bad = json.dumps(event()).replace('"quantity": 2', f'"quantity": {value}')
    rows = agent.parse_events(f'{{"events": [{good}, {bad}]}}', INVENTORY, 3.0)

    assert rows[0]["review_reasons"] == []
    assert rows[1]["quantity"] is None
    assert "quantity_missing_or_invalid" in rows[1]["review_reasons"]
    json.dumps(rows, allow_nan=False)


def test_held_events_are_shown_again_after_the_video_is_applied():
    first = agent.apply_events(
        INVENTORY, parsed(event(), event(time_seconds=2.5, direction="uncertain")), "mixed"
    )
    stored = agent.Inventory.model_validate(first["proposed_inventory"])
    again = agent.apply_events(stored, parsed(event()), "mixed")

    assert [row["direction"] for row in first["needs_parent_review"]] == ["uncertain"]
    assert again["status"] == "already_applied"
    assert again["ready"] == []
    assert again["needs_parent_review"] == first["needs_parent_review"]
    assert again["proposed_inventory"]["items"][0]["quantity"] == 6  # ready applied once


def test_applied_video_is_not_sent_again(clip):
    calls = []

    def send(payload, **kwargs):
        calls.append(1)
        return json.dumps({"events": [event()]}), {}

    first = agent.analyze_video(clip, INVENTORY, api_key="key", detector=lambda _: [], send=send)
    stored = agent.Inventory.model_validate(first["proposal"]["proposed_inventory"])
    again = agent.analyze_video(clip, stored, api_key="key", detector=lambda _: [], send=send)

    assert again["status"] == "already_applied"
    assert calls == [1]


def test_oversized_video_is_rejected_before_hashing(tmp_path, monkeypatch):
    path = tmp_path / "big.mp4"
    path.write_bytes(b"0" * 16)
    monkeypatch.setattr(agent, "MAX_FILE_BYTES", 8)
    monkeypatch.setattr(agent.hashlib, "sha256", lambda: pytest.fail("hashed before size check"))

    with pytest.raises(ValueError, match="50 MiB"):
        agent.analyze_video(path, INVENTORY, detector=lambda _: [])


def test_saved_preview_is_applied_without_a_model_call(clip):
    report = agent.analyze_video(
        clip,
        INVENTORY,
        api_key="key",
        detector=lambda _: [],
        send=lambda *a, **k: (json.dumps({"events": [event()]}), {}),
    )
    saved = json.loads(json.dumps([report]))

    applied, results = agent.apply_saved_proposal(INVENTORY, saved)

    assert results[0]["ready"][0]["stock_after"] == 6
    assert applied.items[0].quantity == 6
    assert applied.applied_video_hashes == [report["video_sha256"]]


def test_saved_preview_is_refused_when_stock_changed(clip):
    report = agent.analyze_video(
        clip,
        INVENTORY,
        api_key="key",
        detector=lambda _: [],
        send=lambda *a, **k: (json.dumps({"events": [event(direction="out", quantity=1)]}), {}),
    )
    changed = INVENTORY.model_copy(deep=True)
    changed.items[0].quantity = 1  # someone used eggs after the preview

    applied, results = agent.apply_saved_proposal(changed, [report])

    assert results == [{"input": "clip.mp4", "status": "preview_outdated"}]
    assert applied.items[0].quantity == 1 and applied.applied_video_hashes == []


def test_mask_changes_only_the_padded_face_box():
    frame = np.random.default_rng(0).integers(0, 255, (480, 640, 3), dtype=np.uint8)

    masked = agent.mask_faces(frame, [(100, 100, 50, 50)])

    changed = np.argwhere((masked != frame).any(axis=2))
    assert changed.size
    assert changed[:, 0].min() >= 90 and changed[:, 0].max() < 160
    assert changed[:, 1].min() >= 90 and changed[:, 1].max() < 160


def test_clip_keeps_source_resolution(clip):
    samples, _, rate = agent.sample_video(clip, detector=lambda _: [])
    data = agent.encode_clip(samples, rate)

    path = clip.with_name("sent.mp4")
    path.write_bytes(data)
    capture = cv2.VideoCapture(str(path))
    try:
        assert (capture.get(cv2.CAP_PROP_FRAME_WIDTH), capture.get(cv2.CAP_PROP_FRAME_HEIGHT)) == (
            640,
            480,
        )
        assert round(capture.get(cv2.CAP_PROP_FPS)) == 24
    finally:
        capture.release()


def test_default_policy_withholds_only_the_face_frame(clip):
    seen = {"count": 0}

    def detector(frame):
        seen["count"] += 1
        return [(100, 100, 80, 80)] if seen["count"] == 1 else []

    samples, _, _ = agent.sample_video(clip, detector=detector)

    assert samples[0][1] is None and samples[0][2] == "FACE_DETECTED"
    assert all(jpeg is not None for _, jpeg, _ in samples[1:])  # no neighbour blackout


def test_dark_frames_are_withheld_before_the_face_check(tmp_path):
    path = tmp_path / "dark.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (640, 480))
    for _ in range(30):
        writer.write(np.zeros((480, 640, 3), dtype=np.uint8))
    writer.release()
    calls = []

    samples, _, _ = agent.sample_video(path, detector=lambda frame: calls.append(1) or [])

    assert {status for _, _, status in samples} == {"IMAGE_LIGHTING"}
    assert calls == []
