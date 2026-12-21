from contextlib import nullcontext
from datetime import date, datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymysql.err import OperationalError

from app.api import dinner_plans
from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.main import app


@pytest.fixture
def history(monkeypatch):
    household = str(uuid4())
    user = AuthenticatedUser(str(uuid4()), frozenset({household}))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(dinner_plans, "open_mysql", nullcontext)
    with TestClient(app) as client:
        yield client, household


def plan(status="approved"):
    return {
        "plan_id": str(uuid4()),
        "meal_date": date(2026, 12, 2),
        "version": 1,
        "status": status,
        "approved_at": datetime(2026, 12, 2, tzinfo=timezone.utc),
        "approved_by": str(uuid4()),
        "menu": {"name": "저녁", "internal": "hidden"},
        "food_groups": [],
        "meal_record_jobs": [],
    }


def test_list_returns_cursor_and_scopes_query(history, monkeypatch):
    client, hid = history
    first, second = plan(), plan("substitute")
    store = Mock(side_effect=[[first, second], [second]])
    monkeypatch.setattr(dinner_plans, "list_dinner_plans", store)
    path = f"/v1/households/{hid}/dinner-plans"
    params = {"limit": 1, "start_date": "2026-12-02", "end_date": "2026-12-02"}
    page = client.get(path, params=params)
    assert page.status_code == 200
    assert page.headers["Cache-Control"] == "no-store"
    data = page.json()
    assert data["items"][0]["plan_id"] == first["plan_id"]
    assert "approved_by" not in data["items"][0]
    assert "internal" not in data["items"][0]["menu"]
    next_page = client.get(path, params={**params, "cursor": data["next_cursor"]}).json()
    assert next_page["items"][0]["plan_id"] == second["plan_id"]
    assert next_page["next_cursor"] is None
    assert store.call_args.args[1] == hid
    assert store.call_args.kwargs == {
        "start_date": first["meal_date"],
        "end_date": first["meal_date"],
        "before": (first["meal_date"], first["plan_id"]),
        "limit": 2,
    }


@pytest.mark.parametrize("status", ["approved", "substitute"])
def test_detail_exposes_only_public_fields(history, monkeypatch, status):
    client, hid = history
    row = plan(status)
    row["ingredient_resolutions"] = [{"proof_id": "hidden-proof"}]
    if status == "approved":
        row["child_tip"] = "아이 몫을 먼저 덜어 주세요."
        row["side_dishes"] = [
            {
                "menu_id": "S01",
                "version": 4,
                "name": "두부국",
                "place": "soup",
                "internal": "hidden",
            }
        ]
        row["ingredient_checks"] = [
            {"ingredient_id": "onion", "name": "양파", "present": True, "confirmed_by": "hidden"}
        ]
        row["ingredients"] = [
            {
                "ingredient_id": "oil",
                "name": "식용유",
                "unit": "약간",
                "need_min": None,
                "need_max": None,
                "presence": True,
                "to_buy": False,
            }
        ]
        row["to_buy"] = []
    else:
        row["product"] = {
            "product_id": "P1",
            "name": "대체 메뉴",
            "source": "mock",
            "label_hash": "hidden",
        }
    store = Mock(return_value=row)
    monkeypatch.setattr(dinner_plans, "read_dinner_plan", store)

    response = client.get(f"/v1/households/{hid}/dinner-plans/{row['plan_id']}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert "hidden" not in response.text
    assert response.json()["approved_at"].endswith("Z")
    if status == "approved":
        assert response.json()["child_tip"] == row["child_tip"]
        assert response.json()["side_dishes"] == [
            {"menu_id": "S01", "version": 4, "name": "두부국", "place": "soup", "child_tip": None}
        ]
        assert response.json()["ingredient_checks"][0] == {
            "ingredient_id": "onion",
            "name": "양파",
            "present": True,
            "without": None,
        }
        ingredient = response.json()["ingredients"][0]
        assert ingredient["need_min"] is None and ingredient["need_max"] is None
    else:
        assert response.json()["product"]["product_id"] == "P1"
        assert response.json()["ingredients"] is None and response.json()["to_buy"] is None
    assert store.call_args.args[1:] == (hid, row["plan_id"])


@pytest.mark.parametrize(("children", "prefix"), [(1, ""), (2, "아이 1명당 ")])
def test_detail_shows_saved_challenge_form_and_keeps_meat_in_grams(
    history, monkeypatch, children, prefix
):
    client, hid = history
    form = "데친 브로콜리 송이 2~3개(한 송이 3cm 안팎)"
    ingredients = [
        dict(
            ingredient_id="broccoli",
            name="브로콜리",
            need_min=10 * children,
            need_max=20 * children,
        ),
        dict(ingredient_id="pork", name="돼지갈비", need_min=300, need_max=400),
    ]
    ingredients = [{**item, "unit": "g", "to_buy": False} for item in ingredients]
    row = {
        **plan(),
        "ingredients": ingredients,
        "challenge_vegetable": "브로콜리",
        "challenge_guide": {"form": form},
        "basis_servings": {"adult": 2, "child": children},
    }
    monkeypatch.setattr(dinner_plans, "read_dinner_plan", Mock(return_value=row))

    response = client.get(f"/v1/households/{hid}/dinner-plans/{row['plan_id']}")

    assert response.status_code == 200
    assert response.json()["ingredients"] == [
        {**ingredients[0], "presence": None, "display_amount": prefix + form},
        {**ingredients[1], "presence": None, "display_amount": None},
    ]


def test_outside_household_matches_missing_plan(history, monkeypatch):
    client, hid = history
    store = Mock(return_value=None)
    monkeypatch.setattr(dinner_plans, "read_dinner_plan", store)
    plan_id = uuid4()
    outside = client.get(f"/v1/households/{uuid4()}/dinner-plans/{plan_id}")
    store.assert_not_called()
    absent = client.get(f"/v1/households/{hid}/dinner-plans/{plan_id}")
    assert outside.status_code == absent.status_code == 404
    assert outside.json()["error"]["code"] == absent.json()["error"]["code"]


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"cursor": "garbage"}, "INVALID_CURSOR"),
        ({"start_date": "2026-12-03", "end_date": "2026-12-02"}, "INVALID_DATE_RANGE"),
        ({"limit": 101}, "VALIDATION_ERROR"),
    ],
)
def test_list_rejects_invalid_query(history, params, code):
    client, hid = history
    response = client.get(f"/v1/households/{hid}/dinner-plans", params=params)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def test_list_requires_authentication_and_handles_store_failure(history, monkeypatch):
    client, hid = history
    path = f"/v1/households/{hid}/dinner-plans"
    monkeypatch.setattr(dinner_plans, "list_dinner_plans", Mock(side_effect=OperationalError(2006)))
    assert client.get(path).status_code == 503
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: None)
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("detail", [False, True])
@pytest.mark.parametrize(
    ("result", "invalid_approved_at"),
    [
        ('{"private-value":', False),
        ('["private-value"]', False),
        ('{"menu":"private-value"}', False),
        ('{"status":"approved","menu":{"name":"저녁"}}', True),
    ],
)
def test_invalid_stored_plan_returns_safe_500(
    history, monkeypatch, caplog, detail, result, invalid_approved_at
):
    client, hid = history
    row = plan()
    stored = (
        row["plan_id"],
        row["meal_date"],
        row["version"],
        row["approved_by"],
        "private-value" if invalid_approved_at else row["approved_at"],
        result,
    )
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = stored
    valid = (
        str(uuid4()),
        row["meal_date"],
        row["version"],
        row["approved_by"],
        row["approved_at"],
        '{"status":"approved","menu":{"name":"정상 계획"}}',
    )
    cursor.fetchall.return_value = [] if detail else [valid, stored]
    monkeypatch.setattr(dinner_plans, "open_mysql", lambda: nullcontext(connection))

    path = f"/v1/households/{hid}/dinner-plans"
    response = client.get(f"{path}/{row['plan_id']}" if detail else path)

    assert response.status_code == 500
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == "DINNER_PLAN_DATA_INVALID"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "invalid stored dinner plan" in caplog.text
    assert "private-value" not in response.text
    assert "private-value" not in caplog.text
    assert "items" not in response.json()


@pytest.fixture
def meal_check(history, monkeypatch):
    client, hid = history
    monkeypatch.setitem(
        app.dependency_overrides,
        get_authenticated_user,
        lambda: AuthenticatedUser(
            "parent", frozenset({hid}), (HouseholdMembership(hid, "parent"),)
        ),
    )
    return client, hid, uuid4(), uuid4(), uuid4()


def test_late_meal_check_returns_waiting_job(meal_check, monkeypatch):
    client, hid, plan_id, child_id, request_key = meal_check
    job_id = uuid4()
    store = Mock(return_value=str(job_id))
    monkeypatch.setattr(dinner_plans, "open_meal_check", store)
    reply = client.post(
        f"/v1/households/{hid}/dinner-plans/{plan_id}/meal-check",
        json={"child_id": str(child_id)},
        headers={"Idempotency-Key": str(request_key)},
    )
    assert reply.status_code == 202
    assert reply.headers["Cache-Control"] == "no-store"
    assert reply.json() == {"job_id": str(job_id), "status": "needs_input"}
    kwargs = store.call_args.kwargs
    assert kwargs.pop("now").utcoffset() == timezone.utc.utcoffset(None)
    assert kwargs == {
        "actor_id": "parent",
        "household_id": hid,
        "plan_id": str(plan_id),
        "child_id": str(child_id),
        "idempotency_key": request_key,
    }


@pytest.mark.parametrize(
    ("role", "status", "code"),
    [
        (None, 401, "UNAUTHENTICATED"),
        ("outside", 404, "DINNER_PLAN_NOT_FOUND"),
        ("member", 403, "FORBIDDEN"),
    ],
)
def test_late_meal_check_requires_parent(meal_check, monkeypatch, role, status, code):
    client, hid, plan_id, child_id, request_key = meal_check
    memberships = (HouseholdMembership(hid, "member"),) if role == "member" else ()
    user = AuthenticatedUser("adult", frozenset(m.household_id for m in memberships), memberships)
    monkeypatch.setitem(
        app.dependency_overrides, get_authenticated_user, lambda: None if role is None else user
    )
    store = Mock()
    monkeypatch.setattr(dinner_plans, "open_meal_check", store)
    reply = client.post(
        f"/v1/households/{hid}/dinner-plans/{plan_id}/meal-check",
        json={"child_id": str(child_id)},
        headers={"Idempotency-Key": str(request_key)},
    )
    assert reply.status_code == status
    assert reply.json()["error"]["code"] == code
    store.assert_not_called()


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (dinner_plans.MealRecordChildNotFound, 404, "DINNER_PLAN_NOT_FOUND"),
        (dinner_plans.MealCheckConflict, 409, "MEAL_CHECK_CONFLICT"),
        (dinner_plans.IdempotencyConflict, 409, "IDEMPOTENCY_CONFLICT"),
        (OperationalError, 503, "DINNER_PLAN_STORE_UNAVAILABLE"),
    ],
)
def test_late_meal_check_maps_store_errors(meal_check, monkeypatch, error, status, code):
    client, hid, plan_id, child_id, request_key = meal_check
    monkeypatch.setattr(dinner_plans, "open_meal_check", Mock(side_effect=error))
    reply = client.post(
        f"/v1/households/{hid}/dinner-plans/{plan_id}/meal-check",
        json={"child_id": str(child_id)},
        headers={"Idempotency-Key": str(request_key)},
    )
    assert reply.status_code == status
    assert reply.headers["Cache-Control"] == "no-store"
    assert reply.json()["error"]["code"] == code


def test_late_meal_check_requires_uuid_key(meal_check, monkeypatch):
    client, hid, plan_id, child_id, _ = meal_check
    store = Mock()
    monkeypatch.setattr(dinner_plans, "open_meal_check", store)
    reply = client.post(
        f"/v1/households/{hid}/dinner-plans/{plan_id}/meal-check",
        json={"child_id": str(child_id)},
    )
    assert reply.status_code == 422
    store.assert_not_called()


@pytest.mark.parametrize(
    ("menu", "status", "expected"),
    [
        ({"menu_id": "F0873", "version": 1}, "approved", True),
        ({"menu_id": "C001", "version": 1}, "approved", False),
        ({}, "approved", False),
        ({"menu_id": "F0873", "version": 1}, "substitute", False),
    ],
)
def test_detail_says_whether_the_menu_uses_an_oven(history, monkeypatch, menu, status, expected):
    client, hid = history
    row = plan(status)
    row["menu"].update(menu)
    monkeypatch.setattr(dinner_plans, "read_dinner_plan", Mock(return_value=row))
    response = client.get(f"/v1/households/{hid}/dinner-plans/{row['plan_id']}")
    assert response.json()["oven_preheat_supported"] is expected
