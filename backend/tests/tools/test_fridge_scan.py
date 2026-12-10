import json
from unittest.mock import Mock

import pytest

from app.tools import fridge_scan
from app.tools.errors import InvalidVisionResponse, VisionUnavailable
from app.tools.stock_scan_names import map_scanned_items


def _answer(photo_id, items, quality="ok"):
    return json.dumps({"photo_id": photo_id, "photo_quality": quality, "items": items})


def _call(monkeypatch, *answers, can_send=lambda: True):
    sent = []

    def respond(payload, api_key):
        photo_id = json.loads(payload["input"][0]["content"][0]["text"])["photo_id"]
        sent.append(payload)
        answer = answers[len(sent) - 1]
        return answer(photo_id) if callable(answer) else answer

    monkeypatch.setattr(fridge_scan, "_response_text", respond)
    result = fridge_scan.list_fridge_ingredients(
        b"jpeg", model="vision-model", api_key="key", can_send=can_send
    )
    return result, sent


def test_scan_returns_presence_names_only_and_keeps_the_stronger_duplicate(monkeypatch):
    items = [
        {"name": " 양파 ", "status": "uncertain"},
        {"name": "양파", "status": "confirmed"},
        {"name": "두부", "status": "uncertain"},
    ]
    result, sent = _call(monkeypatch, lambda photo_id: _answer(photo_id, items))

    assert result == {
        "photo_quality": "ok",
        "items": [{"name": "양파", "status": "confirmed"}, {"name": "두부", "status": "uncertain"}],
    }
    payload = sent[0]
    assert payload["store"] is False
    assert payload["text"]["format"]["name"] == "fridge_scan"
    assert "신선도" in payload["instructions"]  # the prompt forbids freshness claims


def test_unreadable_photo_has_no_items(monkeypatch):
    result, _ = _call(
        monkeypatch,
        lambda photo_id: _answer(photo_id, [{"name": "양파", "status": "confirmed"}], "unreadable"),
    )
    assert result == {"photo_quality": "unreadable", "items": []}


def test_invalid_output_is_retried_once_then_rejected(monkeypatch):
    result, sent = _call(monkeypatch, "not json", lambda photo_id: _answer(photo_id, []))
    assert (result["items"], len(sent)) == ([], 2)

    with pytest.raises(InvalidVisionResponse):
        _call(monkeypatch, _answer("other-photo", []), "{}")


def test_no_request_without_current_consent(monkeypatch):
    with pytest.raises(VisionUnavailable):
        _call(monkeypatch, "{}", can_send=Mock(return_value=False))


NAMES = {
    "onion": "양파",
    "green_onion": "대파",
    "minced_green_onion": "다진 파",
    "minced_green_onion_2": "다진파",
    "tofu": "두부",
    "soft_tofu": "순두부",
}


def test_mapping_uses_exact_normalized_names_and_never_guesses():
    mapped = map_scanned_items(
        [
            {"name": "양파", "status": "uncertain"},
            {"name": "양 파", "status": "confirmed"},
            {"name": "다진파", "status": "confirmed"},
            {"name": "두부", "status": "confirmed"},
            {"name": "파", "status": "confirmed"},
            {"name": "케첩", "status": "uncertain"},
        ],
        NAMES,
        preferred_ids={"minced_green_onion"},
    )

    assert mapped["recognized"] == [
        {"ingredient_id": "onion", "name": "양파", "seen_as": "양 파", "status": "confirmed"},
        {
            "ingredient_id": "minced_green_onion",
            "name": "다진 파",
            "seen_as": "다진파",
            "status": "confirmed",
        },
        {"ingredient_id": "tofu", "name": "두부", "seen_as": "두부", "status": "confirmed"},
    ]
    green, ketchup = mapped["unmatched"]
    assert green["name"] == "파" and green["suggestions"]
    assert {row["ingredient_id"] for row in green["suggestions"]} <= set(NAMES)
    assert ketchup == {"name": "케첩", "status": "uncertain", "suggestions": []}
