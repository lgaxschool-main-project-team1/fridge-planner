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
            {"name": "두부", "status": "confirmed"},
            {"name": "파", "status": "confirmed"},
            {"name": "케첩", "status": "uncertain"},
        ],
        NAMES,
    )

    assert mapped["recognized"] == [
        {"ingredient_id": "onion", "name": "양파", "seen_as": "양 파", "status": "confirmed"},
        {"ingredient_id": "tofu", "name": "두부", "seen_as": "두부", "status": "confirmed"},
    ]
    green, ketchup = mapped["unmatched"]
    assert green["name"] == "파" and green["reason"] == "not_in_dictionary"
    assert green["suggestions"]
    assert {row["ingredient_id"] for row in green["suggestions"]} <= set(NAMES)
    assert ketchup == {
        "name": "케첩",
        "status": "uncertain",
        "reason": "not_in_dictionary",
        "suggestions": [],
    }


def test_several_matching_ids_are_never_picked_automatically():
    # "다진파" and "다진 파" normalize to the same key: the parent chooses (#352).
    mapped = map_scanned_items(
        [
            {"name": "다진파", "status": "uncertain"},
            {"name": "다진 파", "status": "confirmed"},
        ],
        NAMES,
    )

    assert mapped["recognized"] == []
    assert mapped["unmatched"] == [
        {
            "name": "다진파",
            "status": "confirmed",
            "reason": "multiple",
            "suggestions": [
                {"ingredient_id": "minced_green_onion", "name": "다진 파"},
                {"ingredient_id": "minced_green_onion_2", "name": "다진파"},
            ],
        }
    ]


def test_seed_names_win_and_extra_names_cover_what_the_seed_lacks():
    # A plainly read name is offered as read when only the imported list has it;
    # a name in both lists stays the seed ID instead of becoming "multiple" (#375).
    extra = {
        "fs_onion": "양파",
        "fs_garlic": "마늘",
        "fs_doenjang_1": "된장",
        "fs_doenjang_2": "된장",
        "fs_ginger_paste": "다진 생강",
    }
    mapped = map_scanned_items(
        [
            {"name": "양파", "status": "confirmed"},
            {"name": "마늘", "status": "uncertain"},
            {"name": "된장", "status": "confirmed"},
            {"name": "생강", "status": "confirmed"},
        ],
        NAMES,
        extra,
    )

    assert mapped["recognized"] == [
        {"ingredient_id": "onion", "name": "양파", "seen_as": "양파", "status": "confirmed"},
        {"ingredient_id": "fs_garlic", "name": "마늘", "seen_as": "마늘", "status": "uncertain"},
    ]
    doenjang, ginger = mapped["unmatched"]
    assert doenjang["reason"] == "multiple"
    assert [row["ingredient_id"] for row in doenjang["suggestions"]] == [
        "fs_doenjang_1",
        "fs_doenjang_2",
    ]
    assert ginger["reason"] == "not_in_dictionary"
    assert ginger["suggestions"] == [{"ingredient_id": "fs_ginger_paste", "name": "다진 생강"}]


def test_worker_extra_names_are_the_stock_api_names_outside_the_seed():
    from app.planning.catalog import load_catalog
    from app.tools.stock_scan_names import name_key
    from app.worker.tools_factory import _extra_stock_names, _stock_names

    extra = _extra_stock_names()
    assert extra and not set(extra) & set(_stock_names())
    assert set(extra) | set(_stock_names()) == set(load_catalog(include_imported=True).ingredients)
    read = {name_key(name) for name in extra.values()}
    # Names read from real fridge photos that the seed alone could not offer (12-20 test).
    assert {"마늘", "생강", "된장", "닭고기", "고등어"} <= read


def test_worker_names_come_from_the_seed_dictionary_only():
    from app.planning.catalog import load_catalog
    from app.worker.tools_factory import _stock_names

    names = _stock_names()
    assert names
    assert not any(ingredient_id.startswith("fs_") for ingredient_id in names)
    assert set(names) == set(load_catalog().ingredients)


def test_worker_names_stay_seed_only_with_the_dinner_switch_on(monkeypatch):
    # #375 review: converted menus must not change what a stock photo maps to.
    from app.planning.catalog import load_catalog
    from app.worker import tools_factory

    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    tools_factory._stock_names.cache_clear()
    try:
        names = tools_factory._stock_names()
    finally:
        tools_factory._stock_names.cache_clear()
    assert set(names) == set(load_catalog().ingredients)


def test_prompt_states_the_r1_judgement_boundaries():
    # R1 review on #370: confirmed is preselected, so the boundary must be explicit.
    from app.tools import fridge_scan

    prompt = fridge_scan._PROMPT
    for phrase in ("`confirmed`:", "`uncertain`:", "적지 않음:", "불투명 용기", "일부만 흐리거나"):
        assert phrase in prompt
    assert "신선도" in prompt and "소비기한" in prompt
