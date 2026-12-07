from pathlib import Path
from unittest.mock import Mock

from app.tools import fridge_video_experiment as experiment

INGREDIENTS = [{"ingredient_id": "onion", "name": "양파"}]


def test_rejected_frames_are_never_sent_and_observations_need_parent(monkeypatch):
    def samples(_):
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
    def samples(_):
        yield 0.0, b"passed"

    recognize = Mock()
    monkeypatch.setattr(experiment, "sample_frames", samples)
    monkeypatch.setattr(experiment, "recognize_fridge", recognize)

    result = experiment.evaluate_video(Path("clip.mp4"), INGREDIENTS, model="test")

    recognize.assert_not_called()
    assert result["vision_attempts"] == 0
    assert result["observations"]["onion"]["needs_parent_confirmation"]
