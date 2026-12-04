from http.client import IncompleteRead
from unittest.mock import Mock
from urllib.error import URLError

import pytest

from app.planning.school_meal import draft_from_neis
from app.tools import neis_meals

SOURCE = "neis:B10:1234567"
START = "2026-12-01"
END = "2026-12-02"


def response_with_row(**overrides):
    row = {
        "ATPT_OFCDC_SC_CODE": "B10",
        "SD_SCHUL_CODE": "1234567",
        "MMEAL_SC_CODE": "2",
        "MLSV_YMD": "20261201",
        "DDISH_NM": "현미밥<br/>두부조림 (5.6)<br/>국 (20)",
        **overrides,
    }
    return {
        "mealServiceDietInfo": [
            {"head": [{"list_total_count": 1}, {"RESULT": {"CODE": "INFO-000"}}]},
            {"row": [row]},
        ]
    }


@pytest.fixture(autouse=True)
def neis_key(monkeypatch):
    monkeypatch.setenv("ONEEAT_NEIS_API_KEY", "test-neis-key")


def test_fetch_maps_lunch_and_keeps_unknown_allergens(monkeypatch):
    request = Mock(return_value=response_with_row())
    monkeypatch.setattr(neis_meals, "fetch_neis_json", request)

    assert neis_meals.fetch_neis_meals(SOURCE, START, END) == {
        "status": "ok",
        "rows": [
            {
                "source_id": SOURCE,
                "date": START,
                "meal": "lunch",
                "items": [
                    {"menu": "현미밥", "allergy_numbers": None, "raw": "현미밥"},
                    {
                        "menu": "두부조림",
                        "allergy_numbers": [5, 6],
                        "raw": "두부조림 (5.6)",
                    },
                    {"menu": "국 (20)", "allergy_numbers": None, "raw": "국 (20)"},
                ],
            }
        ],
    }
    params = request.call_args.args[0]
    assert params["MMEAL_SC_CODE"] == "2"
    assert params["ATPT_OFCDC_SC_CODE"] == "B10"
    assert params["SD_SCHUL_CODE"] == "1234567"
    assert params["MLSV_FROM_YMD"] == "20261201"
    assert params["MLSV_TO_YMD"] == "20261202"


def test_no_data_returns_empty_success(monkeypatch):
    monkeypatch.setattr(
        neis_meals, "fetch_neis_json", Mock(return_value={"RESULT": {"CODE": "INFO-200"}})
    )
    assert neis_meals.fetch_neis_meals(SOURCE, START, END) == {
        "status": "ok",
        "rows": [],
    }


def test_live_dotted_allergy_suffix_keeps_standard_numbers_and_unknowns(monkeypatch):
    payload = response_with_row(
        DDISH_NM="쇠고기미역국5.6.16.<br/>총각김치9.<br/>밥<br/>고등어(7)13.<br/>나물25.6."
    )
    monkeypatch.setattr(neis_meals, "fetch_neis_json", Mock(return_value=payload))

    response = neis_meals.fetch_neis_meals(SOURCE, START, END)
    items = response["rows"][0]["items"]

    assert [(item["menu"], item["allergy_numbers"]) for item in items] == [
        ("쇠고기미역국", [5, 6, 16]),
        ("총각김치", [9]),
        ("밥", None),
        ("고등어", None),
        ("나물25.6.", None),
    ]
    assert items[0]["raw"] == "쇠고기미역국5.6.16."


@pytest.mark.parametrize(
    "payload",
    [
        {"RESULT": {"CODE": "ERROR-300"}},
        {"mealServiceDietInfo": []},
        response_with_row(SD_SCHUL_CODE="7654321"),
        response_with_row(MMEAL_SC_CODE="1"),
        response_with_row(MLSV_YMD="20261203"),
    ],
)
def test_invalid_neis_response_is_unavailable(monkeypatch, payload):
    monkeypatch.setattr(neis_meals, "fetch_neis_json", Mock(return_value=payload))
    assert neis_meals.fetch_neis_meals(SOURCE, START, END) == {
        "status": "unavailable",
        "rows": [],
    }


def test_transport_failure_does_not_log_api_key(monkeypatch, caplog):
    request = Mock(side_effect=URLError("https://example.test/?KEY=test-neis-key"))
    monkeypatch.setattr(neis_meals, "fetch_neis_json", request)
    assert neis_meals.fetch_neis_meals(SOURCE, START, END)["status"] == "unavailable"
    assert "test-neis-key" not in caplog.text


def test_missing_key_does_not_call_neis(monkeypatch):
    monkeypatch.delenv("ONEEAT_NEIS_API_KEY")
    request = Mock()
    monkeypatch.setattr(neis_meals, "fetch_neis_json", request)

    assert neis_meals.fetch_neis_meals(SOURCE, START, END)["status"] == "unavailable"
    request.assert_not_called()


@pytest.mark.parametrize(
    ("source", "start", "end"),
    [
        ("photo:B10:1234567", START, END),
        ("neis:B10:123", START, END),
        (SOURCE, "20261201", END),
        (SOURCE, END, START),
        (SOURCE, "2025-01-01", END),
    ],
)
def test_invalid_request_is_rejected_before_http(monkeypatch, source, start, end):
    request = Mock()
    monkeypatch.setattr(neis_meals, "fetch_neis_json", request)

    with pytest.raises(ValueError):
        neis_meals.fetch_neis_meals(source, start, end)

    request.assert_not_called()


def test_incomplete_http_body_is_unavailable(monkeypatch, caplog):
    monkeypatch.setattr(
        neis_meals, "fetch_neis_json", Mock(side_effect=IncompleteRead(b"test-neis-key"))
    )

    assert neis_meals.fetch_neis_meals(SOURCE, START, END) == {
        "status": "unavailable",
        "rows": [],
    }
    assert "IncompleteRead" in caplog.text
    assert "test-neis-key" not in caplog.text


def test_empty_menu_goes_to_parent_review_without_losing_other_days(monkeypatch):
    payload = response_with_row()
    head, data = payload["mealServiceDietInfo"]
    head["head"][0]["list_total_count"] = 2
    data["row"].append({**data["row"][0], "MLSV_YMD": "20261202", "DDISH_NM": ""})
    monkeypatch.setattr(neis_meals, "fetch_neis_json", Mock(return_value=payload))

    response = neis_meals.fetch_neis_meals(SOURCE, START, END)

    assert response["status"] == "ok"
    first, second = response["rows"]
    assert first["date"] == START and first["items"]
    assert second["date"] == END and second["items"] == []
    assert [cell["needs_review"] for cell in draft_from_neis(response["rows"])["cells"]] == [
        False,
        True,
    ]
