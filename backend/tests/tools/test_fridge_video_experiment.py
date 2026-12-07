import json
import sys
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from app.tools import fridge_video_experiment as experiment
from app.tools import package_label_vision
from app.tools.egg_tray_vision import EggTrayFrame, summarize_egg_tray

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
    inspect = Mock(side_effect=lambda _, index: b"clean" if index == 19 else "FACE_DETECTED")
    monkeypatch.setattr(experiment, "_inspect_frame", inspect)

    monkeypatch.setattr(experiment, "_frame_sharpness", lambda *_: 10.0)
    samples = experiment._motion_samples(None, [20, 21], 10, 22)

    assert (19, b"clean") in samples
    assert (21, "FACE_DETECTED") in samples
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

    samples = list(experiment.sample_frames(path, sampling="motion"))

    assert [timestamp for timestamp, _ in samples] == [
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
