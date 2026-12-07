import json
import sys
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from app.graphs.runner import InvalidAnswer
from app.tools import fridge_video_experiment as experiment
from app.tools import package_label_vision
from app.tools.egg_tray_vision import EggTrayFrame, summarize_egg_tray
from app.tools.errors import InvalidVisionResponse, VisionUnavailable
from app.tools.fridge_video_confirmation import preview_video_confirmation
from app.tools.images import validation

INGREDIENTS = [{"ingredient_id": "onion", "name": "양파"}]


def test_rejected_frames_are_never_sent_and_observations_need_parent(monkeypatch):
    def samples(_, **options):
        yield 0.0, "FACE_DETECTED"
        yield 1.0, b"passed-1"
        yield 2.0, b"passed-2"
        yield 3.0, b"passed-3"

    def recognize(frame, required, *, model, api_key, can_send):
        assert required == INGREDIENTS
        assert frame.startswith(b"passed")
        assert can_send()
        status = "not_seen" if frame == b"passed-3" else "confirmed"
        return {
            "photo_quality": "ok",
            "ingredient_results": [{"ingredient_id": "onion", "status": status}],
        }

    monkeypatch.setattr(experiment, "sample_frames", samples)
    monkeypatch.setattr(experiment, "recognize_fridge", recognize)

    result = experiment.evaluate_video(Path("clip.mp4"), INGREDIENTS, model="test", api_key="test")

    assert result["vision_attempts"] == 3
    assert result["frame_status_counts"] == {"FACE_DETECTED": 1, "ok": 3}
    assert result["observations"] == {
        "onion": {
            "observed_in_video": True,
            "supporting_frame_times": [1.0, 2.0],
            "needs_parent_confirmation": True,
        }
    }
    assert result["single_frame_baseline"]["time_seconds"] == 2.0


def test_without_key_runs_only_local_frame_checks(monkeypatch):
    def samples(_, **options):
        yield 0.0, b"passed"

    recognize = Mock()
    monkeypatch.setattr(experiment, "sample_frames", samples)
    monkeypatch.setattr(experiment, "recognize_fridge", recognize)

    result = experiment.evaluate_video(Path("clip.mp4"), INGREDIENTS, model="test")

    recognize.assert_not_called()
    assert result["vision_attempts"] == 0
    assert result["observations"]["onion"]["needs_parent_confirmation"]


class MotionClip:
    def __init__(self, active):
        self.index = -1
        self.active = active

    def grab(self):
        self.index += 1
        return True

    def retrieve(self):
        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        if self.index in self.active:
            frame[10:50, 20:70] = 200
        return True, frame


def test_motion_sampling_targets_a_short_event_between_uniform_samples():
    last = 70
    active = range(14, 17)
    assert not set(experiment._uniform_indexes(last)).intersection(active)

    anchors = experiment._motion_anchors(MotionClip(active), 10, last, None)

    assert any(index in active for index in anchors)
    assert len(anchors) <= experiment.SAMPLE_COUNT


def test_motion_outside_the_camera_entrance_region_does_not_select_anchors():
    assert not experiment._motion_anchors(MotionClip(range(14, 17)), 10, 70, (0.5, 0, 0.5, 1))


def test_motion_replaces_rejected_frame_without_reusing_an_anchor(monkeypatch):
    inspect = Mock(side_effect=lambda _, index: b"clean" if index == 19 else "IMAGE_BLURRY")
    monkeypatch.setattr(experiment, "_inspect_frame", inspect)

    monkeypatch.setattr(experiment, "_frame_sharpness", lambda *_: 10.0)
    samples = experiment._motion_samples(None, [20, 21], 10, 22)

    assert (19, b"clean") in samples
    assert (21, "IMAGE_BLURRY") in samples
    assert len(samples) == experiment.SAMPLE_COUNT
    inspected = [call.args[1] for call in inspect.call_args_list]
    assert inspected.count(19) == 1
    assert len({index for index, _ in samples}) == len(samples)


def test_uniform_fallback_replaces_rejected_motion_slots(monkeypatch):
    monkeypatch.setattr(
        experiment, "_inspect_frame", lambda _, index: b"clean" if index == 0 else "IMAGE_BLURRY"
    )

    monkeypatch.setattr(experiment, "_frame_sharpness", lambda *_: 10.0)
    samples = experiment._motion_samples(None, list(range(21, 29)), 10, 70)

    assert len(samples) == experiment.SAMPLE_COUNT
    assert (0, b"clean") in samples


def test_motion_prefers_a_sharper_nearby_frame_even_when_anchor_passes(monkeypatch):
    frames = {20: b"anchor", 21: b"sharper"}
    monkeypatch.setattr(
        experiment, "_inspect_frame", lambda _, index: frames.get(index, "IMAGE_BLURRY")
    )
    scores = {b"anchor": 20.0, b"sharper": 40.0}
    score = Mock(side_effect=lambda jpeg, _: scores[jpeg])
    monkeypatch.setattr(experiment, "_frame_sharpness", score)
    roi = (0.1, 0.2, 0.3, 0.4)

    samples = experiment._motion_samples(None, [20], 10, 70, roi)

    assert (21, b"sharper") in samples
    assert (20, b"anchor") not in samples
    score.assert_any_call(b"sharper", roi)


def test_no_motion_uses_uniform_samples(tmp_path, monkeypatch):
    path = tmp_path / "still.mp4"
    path.touch()
    capture = Mock()
    capture.get.side_effect = [10, 71]
    monkeypatch.setattr(experiment.cv2, "VideoCapture", Mock(return_value=capture))
    detect = Mock(return_value=[])
    monkeypatch.setattr(experiment, "_motion_anchors", detect)
    monkeypatch.setattr(experiment, "_inspect_frame", Mock(return_value=b"clean"))

    report = experiment.evaluate_video(path, [], model="test", sampling="motion")

    assert report["sampling"] == "motion"
    assert report["effective_sampling"] == "uniform"
    assert [frame["time_seconds"] for frame in report["frames"]] == [
        index / 10 for index in experiment._uniform_indexes(70)
    ]
    capture.release.assert_called_once()


@pytest.mark.parametrize(
    ("views", "minimum", "total"),
    [
        ([("partial", 5), ("partial", 20)], 20, None),
        ([("full", 20), ("full", 20)], 20, 20),
        ([("full", 20), ("full", 20), ("partial", 25)], 25, None),
        ([("full", 20), ("full", 19)], 20, None),
        ([("full", 0), ("full", 0)], 0, 0),
        ([("full", 20), ("full", 20), ("ambiguous", None)], 20, None),
        ([("not_seen", None)], None, None),
    ],
)
def test_tray_counts_are_not_added_across_frames(views, minimum, total):
    frames = [
        {"time_seconds": seconds, "coverage": coverage, "visible_eggs": count}
        for seconds, (coverage, count) in enumerate(views)
    ]
    result = summarize_egg_tray(frames)

    assert result["minimum_visible_eggs"] == minimum
    assert result["estimated_total_eggs"] == total
    assert result["needs_parent_confirmation"] is True


def test_tray_count_only_sends_frames_passing_the_quality_gate(monkeypatch):
    def samples(_, **options):
        yield 0.0, "FACE_DETECTED"
        yield 1.0, b"clean"
        yield 2.0, "IMAGE_BLURRY"

    inspect = Mock(return_value=EggTrayFrame(coverage="partial", visible_eggs=20))
    monkeypatch.setattr(experiment, "sample_frames", samples)
    monkeypatch.setattr(experiment, "inspect_egg_tray", inspect)

    result = experiment.evaluate_egg_tray(
        Path("clip.mp4"), model="test", api_key="test", sampling="motion"
    )

    inspect.assert_called_once_with(b"clean", model="test", api_key="test")
    assert result["egg_tray"]["minimum_visible_eggs"] == 20
    assert result["egg_tray"]["supporting_frame_times"] == [1.0]
    assert result["vision_attempts"] == 1


def test_label_cli_reads_only_passed_frames_and_preserves_printed_fields(
    monkeypatch, tmp_path, capsys
):
    def samples(_, **options):
        assert options["sampling"] == "motion"
        yield 0.0, "FACE_DETECTED"
        yield 0.3, b"passed"
        yield 0.6, b"passed"

    rows = [
        {
            "package_label": {
                "product_name": "두부",
                "declared_weight_text": "300 g",
                "dates": [
                    {"kind": "use_by", "printed_text": "2027.03.15"},
                    {"kind": None, "printed_text": "03/12"},
                ],
            }
        },
        {"package_label": None},
    ]
    response = Mock(side_effect=[json.dumps(row) for row in rows])
    monkeypatch.setattr(package_label_vision, "response_text", response)
    monkeypatch.setattr(experiment, "sample_frames", samples)
    key = tmp_path / "test-key"
    key.write_text("test")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "experiment",
            "clip.mp4",
            "--sampling",
            "motion",
            "--read-package-label",
            "--key-file",
            str(key),
        ],
    )

    experiment.main()
    result = json.loads(capsys.readouterr().out)

    assert result["frames"][0] == {"time_seconds": 0.0, "status": "FACE_DETECTED"}
    assert result["frames"][1]["package_label"] == rows[0]["package_label"]
    assert result["frames"][2]["package_label"] is None
    assert result["vision_attempts"] == 2
    assert response.call_args.args[0]["store"] is False


def test_label_mode_rejects_unknown_structured_fields():
    with pytest.raises(ValueError):
        package_label_vision.PackageLabelFrame.model_validate(
            {
                "package_label": {
                    "product_name": "두부",
                    "declared_weight_text": None,
                    "dates": [],
                    "is_safe": True,
                }
            }
        )


def test_package_summary_does_not_merge_unmatched_packages_or_unknown_dates():
    frames = [
        {
            "time_seconds": 1.2,
            "package_label": {
                "product_name": "무항생제 한돈",
                "declared_weight_text": None,
                "dates": [{"kind": "use_by", "printed_text": "2026년 11월 30일"}],
            },
        },
        {
            "time_seconds": 1.8,
            "package_label": {
                "product_name": "초록마을 무항생제 한돈",
                "declared_weight_text": "300g",
                "dates": [{"kind": None, "printed_text": "11/30"}],
            },
        },
        {
            "time_seconds": 2.0,
            "package_label": {
                "product_name": "다른 포장",
                "declared_weight_text": "150g",
                "dates": [],
            },
        },
        {
            "time_seconds": 3.0,
            "package_label": {
                "product_name": None,
                "declared_weight_text": "150g",
                "dates": [],
            },
        },
    ]
    result = package_label_vision.summarize_single_package(frames, "초록마을 무항생제 한돈")

    assert result["matching_frame_times"] == [1.2, 1.8]
    assert result["declared_weight"] == {"printed_text": "300g", "supporting_frame_times": [1.8]}
    assert result["dates"] == [
        {"kind": "use_by", "printed_text": "2026년 11월 30일", "supporting_frame_times": [1.2]}
    ]


def test_package_summary_withholds_conflicting_readings():
    frames = [
        {
            "time_seconds": i,
            "package_label": {
                "product_name": "두부",
                "declared_weight_text": weight,
                "dates": [{"kind": "use_by", "printed_text": date}],
            },
        }
        for i, weight, date in [(0, "300g", "11/30"), (1, "350g", "11/29")]
    ]

    result = package_label_vision.summarize_single_package(frames, "두부")

    assert result["declared_weight"] is None
    assert result["weight_conflict"] is True
    assert result["dates"] == []
    assert result["conflicting_date_kinds"] == ["use_by"]


def test_label_crop_is_checked_after_full_frame_and_before_vision(monkeypatch):
    def samples(_, **options):
        yield 0.0, "FACE_DETECTED"
        yield 1.0, b"full"
        yield 2.0, b"another"

    region_check = Mock(side_effect=["IMAGE_BLURRY", b"cropped"])
    reader = Mock(return_value=package_label_vision.PackageLabelFrame(package_label=None))
    monkeypatch.setattr(experiment, "sample_frames", samples)
    monkeypatch.setattr(experiment, "_inspect_label_region", region_check)

    result = experiment._evaluate_frame_details(
        Path("clip.mp4"),
        reader,
        model="test",
        api_key="test",
        sampling="motion",
        label_roi=(0.2, 0.2, 0.6, 0.6),
    )

    assert result["frames"][1]["stage"] == "label_crop"
    assert region_check.call_count == 2
    reader.assert_called_once_with(b"cropped", model="test", api_key="test")


def test_video_evidence_guides_the_existing_parent_question_without_committing_presence():
    required = [*INGREDIENTS, {"ingredient_id": "tofu", "name": "두부"}]
    evidence = {"onion": {"observed_in_video": True, "supporting_frame_times": [2.5]}}
    result = preview_video_confirmation(required, evidence)

    assert result["status"] == "waiting"
    assert result["question"]["kind"] == "confirm_ingredients"
    assert [item["ingredient_id"] for item in result["question"]["items"]] == ["tofu", "onion"]
    assert result["video_evidence"]["onion"]["supporting_frame_times"] == [2.5]
    assert result["result"] is None


@pytest.mark.parametrize(("present", "next_stage"), [(False, "A7"), (True, "A8")])
def test_video_confirmation_handoff_uses_parent_answer(present, next_stage):
    evidence = {"onion": {"observed_in_video": True, "supporting_frame_times": [2.5]}}
    answer = {"items": [{"ingredient_id": "onion", "present": present}]}
    result = preview_video_confirmation(INGREDIENTS, evidence, answer)

    assert result["status"] == "done"
    assert result["result"]["status"] == "held"
    assert result["result"]["presence"] == {"onion": present}
    assert result["result"]["suggested_next_stage"] == next_stage


def test_video_confirmation_rejects_answer_for_different_ingredient():
    answer = {"items": [{"ingredient_id": "unasked", "present": True}]}

    with pytest.raises(InvalidAnswer):
        preview_video_confirmation(INGREDIENTS, {}, answer)


def test_label_summary_ignores_whitespace_without_changing_first_observed_text():
    frames = [
        {
            "time_seconds": i,
            "package_label": {
                "product_name": "두부",
                "declared_weight_text": weight,
                "dates": [{"kind": "use_by", "printed_text": date}],
            },
        }
        for i, weight, date in [(1, "300 g", "2026년 12월 10일"), (2, "300g", "2026년12월10일")]
    ]
    result = package_label_vision.summarize_single_package(frames, "두부")

    assert result["declared_weight"] == {"printed_text": "300 g", "supporting_frame_times": [1, 2]}
    assert result["dates"] == [
        {"kind": "use_by", "printed_text": "2026년 12월 10일", "supporting_frame_times": [1, 2]}
    ]


def test_tray_close_frames_do_not_confirm_total():
    frames = [{"time_seconds": t, "coverage": "full", "visible_eggs": 20} for t in (2.4, 2.48)]

    assert summarize_egg_tray(frames)["minimum_visible_eggs"] == 20
    assert summarize_egg_tray(frames)["estimated_total_eggs"] is None


@pytest.mark.parametrize("ingredient_mode", [True, False])
def test_video_distinguishes_invalid_response_from_unavailable(monkeypatch, ingredient_mode):
    def samples(_, **options):
        yield 0.0, b"first"
        yield 1.0, b"second"

    monkeypatch.setattr(experiment, "sample_frames", samples)
    if ingredient_mode:
        inspect = Mock(side_effect=[InvalidVisionResponse(), VisionUnavailable()])
        monkeypatch.setattr(experiment, "recognize_fridge", inspect)
        result = experiment.evaluate_video(
            Path("clip.mp4"), INGREDIENTS, model="test", api_key="test"
        )
    else:
        inspect = Mock(side_effect=[ValueError(), VisionUnavailable()])
        result = experiment._evaluate_frame_details(
            Path("clip.mp4"), inspect, model="test", api_key="test", sampling="uniform"
        )

    assert [frame["status"] for frame in result["frames"]] == [
        "vision_invalid_response",
        "vision_unavailable",
    ]


@pytest.mark.parametrize("face_index", [12, 14, 16])
def test_motion_never_sends_frames_from_face_window(monkeypatch, face_index):
    # At 25 fps, anchor 12 has candidates 8, 10, 12, 14, 16.
    # The uniform frame at 9 is also inside that blocked window.
    def inspect(_, index):
        return "FACE_DETECTED" if index == face_index else str(index).encode()

    def samples(_, **options):
        for index, frame in experiment._motion_samples(None, [12, 45], 25, 63):
            yield index / 25, frame

    def recognize(frame, *_args, **_kwargs):
        assert int(frame) not in range(8, 17)
        assert abs(int(frame) - face_index) > 4
        return {"photo_quality": "ok", "ingredient_results": []}

    monkeypatch.setattr(experiment, "_inspect_frame", inspect)
    monkeypatch.setattr(experiment, "_frame_sharpness", lambda *_: 1.0)
    monkeypatch.setattr(experiment, "sample_frames", samples)
    reader = Mock(side_effect=recognize)
    monkeypatch.setattr(experiment, "recognize_fridge", reader)

    result = experiment.evaluate_video(Path("clip.mp4"), INGREDIENTS, model="test", api_key="test")

    assert reader.call_count > 0
    assert any(frame["status"] in ("FACE_DETECTED", "FACE_NEARBY") for frame in result["frames"])


def test_uniform_face_discovery_blocks_previously_clean_motion_candidate(monkeypatch):
    monkeypatch.setattr(
        experiment,
        "_inspect_frame",
        lambda _, index: "FACE_DETECTED" if index == 9 else str(index).encode(),
    )
    monkeypatch.setattr(experiment, "_frame_sharpness", lambda *_: 1.0)

    samples = experiment._motion_samples(None, [12], 25, 63)

    assert (12, "FACE_NEARBY") in samples
    assert not any(5 <= index <= 16 and isinstance(frame, bytes) for index, frame in samples)


def test_uniform_sampling_does_not_send_neighbours_of_detected_face(tmp_path, monkeypatch):
    clip = tmp_path / "short.mp4"
    clip.touch()
    capture = Mock()
    capture.get.side_effect = [25, 8]
    monkeypatch.setattr(experiment.cv2, "VideoCapture", Mock(return_value=capture))
    monkeypatch.setattr(
        experiment,
        "_inspect_frame",
        lambda _, index: "FACE_DETECTED" if index == 5 else str(index).encode(),
    )

    frames = dict(experiment.sample_frames(clip))

    assert frames[0.0] == b"0"
    assert frames[0.04] == "FACE_NEARBY"
    assert frames[0.2] == "FACE_DETECTED"


@pytest.mark.parametrize(
    ("brightness", "quality_error"), [(10, "IMAGE_LIGHTING"), (128, "IMAGE_BLURRY")]
)
def test_video_evaluates_faces_even_on_quality_rejected_frames(
    monkeypatch, brightness, quality_error
):
    size = validation.MIN_SHORT_SIDE
    frame = np.full((size, size, 3), brightness, dtype=np.uint8)
    capture = Mock()
    capture.read.return_value = (True, frame)
    detector = Mock(side_effect=[True, False])
    monkeypatch.setattr(validation, "_contains_face", detector)

    assert experiment._inspect_frame(capture, 0) == "FACE_DETECTED"
    assert experiment._inspect_frame(capture, 1) == quality_error
    assert detector.call_count == 2

    buffer = experiment.cv2.imencode(".jpg", frame)[1].tobytes()
    detector.reset_mock()
    with pytest.raises(validation.ImageRejected) as error:
        validation.inspect_image(buffer)
    assert error.value.code == quality_error
    detector.assert_not_called()
