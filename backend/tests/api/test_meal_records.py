from contextlib import nullcontext
from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymysql.err import OperationalError

from app.api import meal_records
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.db.households.meal_source import MealSource
from app.db.meal_records import MealRecordChildNotFound
from app.planning.meal_records import build_meal_record


@pytest.fixture
def records_api(monkeypatch):
    household, child = str(uuid4()), str(uuid4())
    user = AuthenticatedUser(str(uuid4()), frozenset({household}))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    connection = Mock()
    monkeypatch.setattr(meal_records, "open_mysql", lambda: nullcontext(connection))
    check_child = Mock()
    monkeypatch.setattr(meal_records, "require_meal_record_child", check_child)
    with TestClient(app) as client:
        yield client, household, child, check_child


def test_calendar_shows_an_independent_day_for_each_date(records_api, monkeypatch):
    client, hid, child, check_child = records_api
    image_id = str(uuid4())
    store = Mock(
        return_value={
            date(2024, 2, 1): (
                {"status": "confirmed", "tasted_knowingly": True, "vegetable": "브로콜리"},
                image_id,
            ),
            date(2024, 2, 2): ({"status": "confirmed", "tasted_knowingly": False}, None),
            date(2024, 2, 3): ({"status": "unconfirmed"}, None),
            date(2024, 2, 4): ({"status": "not_eaten"}, None),
            date(2024, 2, 7): ({"status": "confirmed", "tasted_knowingly": None}, image_id),
            date(2024, 2, 8): ({"status": "confirmed", "tasted_knowingly": None}, None),
        }
    )
    monkeypatch.setattr(meal_records, "read_calendar_records", store)
    monkeypatch.setattr(
        meal_records,
        "read_pending_meal_days",
        Mock(return_value={date(2024, 2, 5), date(2024, 2, 8)}),
    )
    response = client.get(
        f"/v1/households/{hid}/plate-calendar", params={"child_id": child, "month": "2024-02"}
    )
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    result = response.json()
    assert result["child_id"] == child
    assert len(result["days"]) == 29
    assert [(day["status"], day["meal_status"]) for day in result["days"][:6]] == [
        ("tasted", "confirmed"),
        ("not_tasted", "confirmed"),
        ("unrecorded", "unconfirmed"),
        ("unrecorded", "not_eaten"),
        ("pending", None),
        ("unrecorded", None),
    ]
    assert result["days"][0]["image_id"] == image_id
    assert result["days"][1]["image_id"] is None
    assert result["days"][6]["status"] == "taste_unknown"
    assert result["days"][6]["meal_status"] == "confirmed"
    assert result["days"][6]["image_id"] == image_id
    assert result["days"][7]["status"] == "pending"
    assert result["days"][-1]["date"] == "2024-02-29"
    connection = check_child.call_args.args[0]
    check_child.assert_called_once_with(connection, hid, child)
    connection.begin.assert_called_once()
    store.assert_called_once_with(connection, hid, child, date(2024, 2, 1), date(2024, 2, 29))


def test_weekly_balance_uses_confirmed_lunch_and_confirmed_dinner(records_api, monkeypatch):
    client, hid, child, check_child = records_api
    first = date(2024, 2, 5)
    end = date(2024, 2, 11)

    def dinner(day, ate, child_id=child):
        return build_meal_record(
            household_id=hid,
            child_id=child_id,
            meal_date=date(2024, 2, day),
            plan_id="plan",
            ate=ate,
            food_groups=["채소"],
        )

    dinners = Mock(return_value=[dinner(5, True), dinner(6, None), dinner(7, True, "other")])
    monkeypatch.setattr(meal_records, "read_meal_records", dinners)
    child_source = Mock(return_value=(1, MealSource("daycare", "원", "photo:원")))
    monkeypatch.setattr(meal_records, "read_child_meal_source", child_source)
    schedules = Mock(
        return_value=[
            {
                "source_id": "photo:원",
                "date": "2024-02-05",
                "meal": "lunch",
                "confirmed": True,
                "confirmed_empty": False,
                "items": [
                    {"menu": "현미밥", "allergy_numbers": None},
                    {"menu": "미분류 메뉴", "allergy_numbers": None},
                ],
            },
            {
                "source_id": "photo:원",
                "date": "2024-02-06",
                "meal": "lunch",
                "confirmed": True,
                "confirmed_empty": True,
                "items": [],
            },
        ]
    )
    monkeypatch.setattr(meal_records, "read_confirmed_school_meals", schedules)
    response = client.get(
        f"/v1/households/{hid}/weekly-balance",
        params={"child_id": child, "week_start": first.isoformat()},
    )
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    result = response.json()
    assert result["basis"] == "기록된 끼니 기준"
    assert result["recorded_meals"] == 2
    assert "급식 점심의 곡류 1끼" in result["message"]
    assert "확인된 저녁의 채소 1끼" in result["message"]
    assert result["school_lunch"]["confirmed_meals"] == 1
    assert result["school_lunch"]["food_groups"] == {"곡류": 1}
    assert result["school_lunch"]["unclassified_items"] == 1
    assert result["dinner"]["food_groups"] == {"채소": 1}
    assert result["dinner"]["unconfirmed_meals"] == 1
    assert result["dinner"]["unrecorded_days"] == 5
    connection = check_child.call_args.args[0]
    dinners.assert_called_once_with(connection, hid, child, first, end)
    schedules.assert_called_once_with(
        connection, household_id=hid, source_id="photo:원", start=first, end=end, meal="lunch"
    )
    # The lunch follows this child's own institution.
    child_source.assert_called_once_with(connection, household_id=hid, child_id=child)


def test_future_week_does_not_count_unrecorded_days(records_api, monkeypatch):
    client, hid, child, _ = records_api
    meals = Mock()
    monkeypatch.setattr(meal_records, "read_meal_records", meals)
    response = client.get(
        f"/v1/households/{hid}/weekly-balance",
        params={"child_id": child, "week_start": "2999-12-01"},
    )
    assert response.status_code == 200
    assert response.json()["as_of"] is None
    assert response.json()["dinner"]["unrecorded_days"] == 0
    meals.assert_not_called()


@pytest.mark.parametrize(
    ("endpoint", "date_params", "bad_dates"),
    [
        ("plate-calendar", {"month": "2024-02"}, {"month": "2024-13"}),
        ("weekly-balance", {"week_start": "2024-02-05"}, {"week_start": "2024-02-30"}),
    ],
)
def test_meal_views_reject_foreign_children_invalid_dates_and_store_failures(
    records_api, endpoint, date_params, bad_dates
):
    client, hid, child, check_child = records_api
    path = f"/v1/households/{hid}/{endpoint}"
    assert client.get(path, params={"child_id": child, **bad_dates}).status_code == 422
    other = client.get(
        f"/v1/households/{uuid4()}/{endpoint}", params={"child_id": child, **date_params}
    )
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "HOUSEHOLD_NOT_FOUND"
    check_child.assert_not_called()
    check_child.side_effect = MealRecordChildNotFound
    missing = client.get(path, params={"child_id": child, **date_params})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "CHILD_NOT_FOUND"
    check_child.side_effect = OperationalError(2006, "test")
    unavailable = client.get(path, params={"child_id": child, **date_params})
    assert unavailable.status_code == 503
    assert unavailable.headers["Cache-Control"] == "no-store"


def test_weekly_balance_message_names_every_food_group(records_api, monkeypatch):
    """단백질 1끼·채소 1끼가 같으면 둘 다 말한다 (APK 7354 시험에서 채소가 빠졌다)."""
    client, hid, child, _ = records_api
    record = build_meal_record(
        household_id=hid,
        child_id=child,
        meal_date=date(2024, 2, 5),
        plan_id="plan",
        ate=True,
        food_groups=["단백질", "채소"],
    )
    monkeypatch.setattr(meal_records, "read_meal_records", Mock(return_value=[record]))
    monkeypatch.setattr(meal_records, "read_child_meal_source", Mock(return_value=(1, None)))
    response = client.get(
        f"/v1/households/{hid}/weekly-balance",
        params={"child_id": child, "week_start": "2024-02-05"},
    )
    assert response.status_code == 200
    assert "확인된 저녁의 단백질 1끼·채소 1끼" in response.json()["message"]
