import json
from unittest.mock import MagicMock, Mock

import pytest

from app.tools import fridge_vision, vision_response
from app.tools.errors import VisionUnavailable

REQUIRED = [{"ingredient_id": "tofu", "name": "두부"}, {"ingredient_id": "egg", "name": "달걀"}]


def result_for(payload):
    supplied = json.loads(payload["input"][0]["content"][0]["text"])
    return {
        "photo_id": supplied["photo_id"],
        "photo_quality": "ok",
        "photo_issues": [],
        "ingredient_results": [
            {
                "ingredient_id": item["ingredient_id"],
                "status": "not_seen",
                "reason": "no_visible_evidence",
                "evidence": "",
                "retake_hint": {"fridge_zone": None, "frame_region": None},
            }
            for item in supplied["required_ingredients"]
        ],
    }


def recognize(can_send=lambda: True):
    return fridge_vision.recognize_fridge(
        b"jpeg", REQUIRED, model="fixture-model", api_key="fixture-key", can_send=can_send
    )


@pytest.mark.parametrize(
    "problem", ["photo_id", "missing", "duplicate", "foreign", "reason", "hint"]
)
def test_invalid_response_retries_once_and_removes_evidence(monkeypatch, problem):
    def invalid_then_valid(payload, _):
        result = result_for(payload)
        if provider.call_count == 1:
            rows = result["ingredient_results"]
            if problem == "photo_id":
                result["photo_id"] = "some-other-photo"
            elif problem == "missing":
                rows.pop()
            elif problem == "duplicate":
                rows[1] = rows[0]
            elif problem == "foreign":
                rows[1]["ingredient_id"] = "onion"
            elif problem == "reason":
                rows[0]["reason"] = "label_readable"
            else:
                rows[0]["retake_hint"]["frame_region"] = "upper_left"
        return json.dumps(result)

    provider = Mock(side_effect=invalid_then_valid)
    monkeypatch.setattr(fridge_vision, "_response_text", provider)

    result = recognize()

    assert provider.call_count == 2
    assert [row["status"] for row in result["ingredient_results"]] == ["not_seen"] * 2
    assert all("evidence" not in row for row in result["ingredient_results"])


def test_invalid_output_stops_after_two_calls(monkeypatch):
    provider = Mock(return_value="invalid JSON")
    monkeypatch.setattr(fridge_vision, "_response_text", provider)

    with pytest.raises(VisionUnavailable, match="validation"):
        recognize()

    assert provider.call_count == 2


def test_consent_is_rechecked_before_retry(monkeypatch):
    provider = Mock(return_value="invalid JSON")
    monkeypatch.setattr(fridge_vision, "_response_text", provider)

    with pytest.raises(VisionUnavailable, match="consent"):
        recognize(Mock(side_effect=[True, False]))

    provider.assert_called_once()


@pytest.mark.parametrize("length", [80, 81])
def test_evidence_length_uses_the_same_limit_for_schema_and_validation(length, monkeypatch):
    def provider(payload, _):
        schema = payload["text"]["format"]["schema"]
        assert schema["$defs"]["_Ingredient"]["properties"]["evidence"]["maxLength"] == 80
        result = result_for(payload)
        result["ingredient_results"][0]["evidence"] = "가" * length
        return json.dumps(result)

    monkeypatch.setattr(fridge_vision, "_response_text", provider)

    if length == 81:
        with pytest.raises(VisionUnavailable, match="validation"):
            recognize()
    else:
        assert "evidence" not in recognize()["ingredient_results"][0]


def test_responses_transport_sends_strict_schema_and_jpeg_without_storing(monkeypatch):
    connection = MagicMock()
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 200
    required = [
        {"ingredient_id": f"ingredient-{index}", "name": f"재료 {index}"} for index in range(6)
    ]

    def send(method, path, *, body, headers):
        assert (method, path) == ("POST", "/v1/responses")
        assert headers["Authorization"] == "Bearer fixture-key"
        payload = json.loads(body)
        assert payload["store"] is False
        assert payload["max_output_tokens"] == 4096
        assert payload["text"]["format"]["strict"] is True
        assert "사진 품질을 먼저 판정한다." in payload["instructions"]
        assert payload["input"][0]["content"][1]["image_url"] == "data:image/jpeg;base64,anBlZw=="
        response.read.return_value = json.dumps(
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps(result_for(payload)),
                            }
                        ],
                    }
                ],
            }
        ).encode()

    connection.request.side_effect = send
    monkeypatch.setattr(vision_response, "HTTPSConnection", Mock(return_value=connection))

    result = fridge_vision.recognize_fridge(
        b"jpeg", required, model="fixture-model", api_key="fixture-key", can_send=lambda: True
    )
    assert result["photo_quality"] == "ok"
    assert len(result["ingredient_results"]) == 6
    connection.close.assert_called_once()
