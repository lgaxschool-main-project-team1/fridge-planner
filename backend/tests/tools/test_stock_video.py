"""Worker side of the fridge video import (#125 (가)): private read, agent, deletion."""

import io
import os
import subprocess
import sys
from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.tools import stock_video
from app.tools.stock_video import StockVideoReader, video_object_key

HOME = str(uuid4())


@pytest.fixture
def reader(monkeypatch, tmp_path):
    key = tmp_path / "gemini"
    key.write_text("AIza-test-key\n")
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "private-bucket")
    monkeypatch.setenv("ONEEAT_VIDEO_KEY_FILE", str(key))
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_POLICY_VERSION", "v1")
    s3 = Mock()
    s3.get_object.side_effect = lambda **_: {"Body": io.BytesIO(b"\x00\x00\x00\x18ftypmp42")}
    monkeypatch.setattr(stock_video, "photo_s3_client", lambda: s3)
    return StockVideoReader(HOME), s3


def test_read_runs_the_agent_and_always_deletes_the_original(reader, monkeypatch):
    tool, s3 = reader
    video_id = str(uuid4())
    analyze = Mock(return_value={"status": "ok", "events": [{"direction": "in"}]})
    monkeypatch.setattr(stock_video.agent, "analyze_video", analyze)

    assert tool.read(video_id, stock_video.agent.Inventory()) == {
        "status": "ok",
        "events": [{"direction": "in"}],
    }
    assert analyze.call_args.kwargs["api_key"] == "AIza-test-key"
    key = video_object_key(HOME, video_id)
    assert s3.delete_object.call_args.kwargs == {"Bucket": "private-bucket", "Key": key}

    analyze.side_effect = ValueError("Video exceeds 30 seconds")
    assert tool.read(video_id, stock_video.agent.Inventory())["status"] == "too_long"
    assert s3.delete_object.call_count == 2


def test_openai_style_keys_are_never_sent_to_google(monkeypatch, tmp_path):
    key = tmp_path / "k"
    key.write_text("sk-openai")
    monkeypatch.setenv("ONEEAT_VIDEO_KEY_FILE", str(key))
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "b")
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_POLICY_VERSION", "v1")
    assert StockVideoReader(HOME).consent_ok() is False


def test_consent_must_be_current(reader, monkeypatch):
    tool, _ = reader
    consent = Mock()
    consent.choices.service_use = True
    consent.policy_version = "v0"
    monkeypatch.setattr(stock_video, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(stock_video, "read_current_consent", lambda cursor, hid: consent)
    assert tool.consent_ok() is False
    consent.policy_version = "v1"
    assert tool.consent_ok() is True


def test_discard_deletes_without_reading(reader):
    tool, s3 = reader
    ids = [str(uuid4()), "not-a-uuid"]
    tool.discard(ids)
    s3.get_object.assert_not_called()
    assert s3.delete_object.call_count == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [("", "gemini-3.8-flash"), ("  ", "gemini-3.8-flash"), ("gemini-test", "gemini-test")],
)
def test_empty_video_model_uses_the_default(value, expected):
    """Compose sends ONEEAT_VIDEO_MODEL="" when it is unset (#429). The default is read at
    import time, so a fresh interpreter starts with the value as the Worker does."""
    code = (
        "from app.tools.stock_video import StockVideoReader; "
        f"print(StockVideoReader({HOME!r}).model)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "ONEEAT_VIDEO_MODEL": value},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == expected
