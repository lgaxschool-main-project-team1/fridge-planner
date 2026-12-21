import json
from contextlib import nullcontext
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pymysql.err import OperationalError

from app.db.households.consents import ConsentChoices, ConsentState
from app.tools import fridge_vision
from app.tools.errors import VisionUnavailable
from app.tools.images import fridge

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "image_validation"


@pytest.fixture
def configured(monkeypatch, tmp_path):
    key_file = tmp_path / "openai_api_key"
    key_file.write_text("fixture-key\n")
    for name, value in {
        "ONEEAT_FRIDGE_VISION_MODEL": "fixture-model",
        "ONEEAT_FRIDGE_VISION_POLICY_VERSION": "disclosed-v1",
        "ONEEAT_PHOTO_BUCKET": "fixture-bucket",
        "ONEEAT_FRIDGE_VISION_KEY_FILE": str(key_file),
    }.items():
        monkeypatch.setenv(name, value)
    return fridge.FridgePhotoTools(str(uuid4()))


@pytest.mark.parametrize("file_state", ["unset", "missing", "empty", "invalid"])
def test_unavailable_key_file_keeps_vision_disabled(monkeypatch, tmp_path, file_state):
    key_file = tmp_path / "api-key"
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-used")
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_MODEL", "fixture-model")
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_POLICY_VERSION", "fixture-consent")
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "fixture-bucket")
    if file_state == "unset":
        monkeypatch.delenv("ONEEAT_FRIDGE_VISION_KEY_FILE", raising=False)
    else:
        monkeypatch.setenv("ONEEAT_FRIDGE_VISION_KEY_FILE", str(key_file))
        if file_state in {"empty", "invalid"}:
            key_file.write_bytes(b" \n" if file_state == "empty" else b"\xff")
    tools = fridge.FridgePhotoTools(str(uuid4()))
    assert tools.check_photo_quality(str(uuid4())) == {
        "ok": False,
        "reason": "vision_unavailable",
    }


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        ("missing", "vision_unavailable"),
        ("wrong_version", "vision_unavailable"),
        ("revoked", "vision_unavailable"),
        ("image_unavailable", "photo_unavailable"),
    ],
)
def test_unavailable_consent_or_photo_stops_before_s3(
    monkeypatch, configured, caplog, problem, reason
):
    image_id = uuid4()
    connection = Mock()
    monkeypatch.setattr(fridge, "open_mysql", lambda: nullcontext(connection))
    consent = {
        "missing": ConsentState(0, ConsentChoices()),
        "wrong_version": ConsentState(1, ConsentChoices(service_use=True), "old"),
        "revoked": ConsentState(2, ConsentChoices(), "disclosed-v1"),
        "image_unavailable": ConsentState(1, ConsentChoices(service_use=True), "disclosed-v1"),
    }[problem]
    monkeypatch.setattr(fridge, "read_current_consent", Mock(return_value=consent))
    lookup = Mock(return_value=None)
    storage = Mock()
    monkeypatch.setattr(fridge, "read_stored_fridge_key", lookup)
    monkeypatch.setattr(fridge, "photo_s3_client", storage)

    with caplog.at_level("INFO", logger=fridge.__name__):
        result = configured.check_photo_quality(str(image_id))

    assert result == {
        "ok": False,
        "reason": reason,
    }
    if problem == "image_unavailable":
        lookup.assert_called_once_with(
            connection, household_id=configured.household_id, image_id=image_id
        )
    else:
        lookup.assert_not_called()
        assert "Fridge Vision disabled without current photo transfer consent" in caplog.text
    storage.assert_not_called()


def test_face_detected_stops_before_vision(monkeypatch, configured):
    image_id = str(uuid4())
    body = BytesIO((FIXTURES / "plate_with_distant_face.jpg").read_bytes())
    monkeypatch.setattr(configured, "_authorized_key", Mock(return_value="images/fridge/one"))
    s3 = Mock()
    s3.get_object.return_value = {"Body": body}
    monkeypatch.setattr(fridge, "photo_s3_client", lambda: s3)
    recognize = Mock()
    monkeypatch.setattr(fridge, "recognize_fridge", recognize)

    assert configured.check_photo_quality(image_id) == {"ok": False, "reason": "face_detected"}
    assert body.closed
    with pytest.raises(VisionUnavailable):
        configured.recognize_ingredients(image_id, [])
    recognize.assert_not_called()


def test_photo_db_failure_is_logged_as_unavailable(monkeypatch, configured, caplog):
    monkeypatch.setattr(
        fridge, "open_mysql", Mock(side_effect=OperationalError(2013, "private DB message"))
    )
    storage = Mock()
    monkeypatch.setattr(fridge, "photo_s3_client", storage)

    assert configured.check_photo_quality(str(uuid4())) == {
        "ok": False,
        "reason": "vision_unavailable",
    }
    assert "Fridge Vision photo authorization lookup failed" in caplog.text
    assert "private DB message" not in caplog.text
    storage.assert_not_called()


@pytest.mark.parametrize("consent_revoked", [False, True])
def test_photo_and_consent_are_checked_again_before_provider_call(
    monkeypatch, configured, consent_revoked
):
    image_id = str(uuid4())
    active = ConsentState(1, ConsentChoices(service_use=True), "disclosed-v1")
    latest = ConsentState(2, ConsentChoices(), "disclosed-v1") if consent_revoked else active
    monkeypatch.setattr(fridge, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(fridge, "read_current_consent", Mock(side_effect=[active, latest]))
    key = Mock(side_effect=["images/fridge/one", None])
    monkeypatch.setattr(fridge, "read_stored_fridge_key", key)
    s3 = Mock()
    s3.get_object.return_value = {"Body": BytesIO(b"fixture")}
    monkeypatch.setattr(fridge, "photo_s3_client", lambda: s3)
    inspect = Mock(return_value=b"cleaned-jpeg")
    monkeypatch.setattr(fridge, "inspect_image", inspect)
    provider = Mock()
    monkeypatch.setattr("app.tools.fridge_vision._response_text", provider)

    assert configured.check_photo_quality(image_id)["ok"] is True
    inspect.assert_called_once_with(
        b"fixture", face_score_threshold=fridge.FRIDGE_FACE_SCORE_THRESHOLD
    )
    with pytest.raises(VisionUnavailable, match="consent"):
        configured.recognize_ingredients(image_id, [{"ingredient_id": "egg", "name": "달걀"}])
    assert key.call_count == (1 if consent_revoked else 2)
    provider.assert_not_called()
    s3.get_object.assert_called_once_with(Bucket="fixture-bucket", Key="images/fridge/one")


def test_runtime_fridge_prompt_matches_reviewed_doc_and_f01_manifest():
    vision_docs = Path(__file__).resolve().parents[4] / "docs" / "vision"
    smoke = vision_docs / "f01-smoke"
    manifest = json.loads((smoke / "f01_smoke_inputs.json").read_text(encoding="utf-8"))
    document = (smoke / manifest["prompt_path"]).read_text(encoding="utf-8")

    assert sha256(document.encode("utf-8")).hexdigest() == manifest["prompt_sha256"]
    section = document.split("### Vision 프롬프트", 1)[1].split("### R2·R3 연동과 평가", 1)[0]
    assert fridge_vision._PROMPT == section.strip()
