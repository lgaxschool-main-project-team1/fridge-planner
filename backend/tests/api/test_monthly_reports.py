from contextlib import nullcontext
from datetime import date, datetime
from unittest.mock import Mock
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.api import monthly_reports
from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.main import app
from app.graphs.graph_d import build_graph_d
from app.tools.monthly_report_demo import load_demo_report

HOUSEHOLD = str(uuid4())
CHILD = str(uuid4())
JOB = str(uuid4())
ROUTE = f"/v1/households/{HOUSEHOLD}/monthly-reports"


def authenticated(role):
    return AuthenticatedUser(
        user_id=str(uuid4()),
        household_ids=frozenset([HOUSEHOLD]),
        households=(HouseholdMembership(HOUSEHOLD, role),),
    )


def test_create_uses_server_clock_and_publishes_only_new_job(monkeypatch):
    user = authenticated("parent")
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(monthly_reports, "open_mysql", lambda: nullcontext("db"))
    start = Mock(side_effect=[(JOB, True), (JOB, False)])
    publish = Mock()
    monkeypatch.setattr(monthly_reports, "start_monthly_report", start)
    monkeypatch.setattr(monthly_reports, "publish_job", publish)
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    payload = {
        "child_id": CHILD,
        "month": today.isoformat()[:7],
        "data_source": "demo_30d",
        "as_of": "2000-01-01",
    }

    with TestClient(app) as client:
        assert client.post(ROUTE, json=payload).json() == {"job_id": JOB}
        assert client.post(ROUTE, json=payload).status_code == 202
        assert client.post(ROUTE, json={**payload, "month": "9999-12"}).status_code == 422

    publish.assert_called_once_with(JOB)
    assert start.call_count == 2
    assert all(call.kwargs["as_of"] == today for call in start.call_args_list)


def test_member_cannot_start_or_read_reports(monkeypatch):
    monkeypatch.setitem(
        app.dependency_overrides, get_authenticated_user, lambda: authenticated("member")
    )
    store = Mock()
    monkeypatch.setattr(monthly_reports, "open_mysql", store)
    with TestClient(app) as client:
        assert (
            client.post(
                ROUTE, json={"child_id": CHILD, "month": "2026-10", "data_source": "demo_30d"}
            ).status_code
            == 403
        )
        assert client.get(ROUTE).status_code == 403
        assert client.get(f"{ROUTE}/{JOB}").status_code == 403
    store.assert_not_called()


def test_synthetic_inputs_run_through_graph_d_with_unconfirmed_dinner_excluded():
    class Tools:
        load_report_data = staticmethod(load_demo_report)

    graph = build_graph_d(Tools(), InMemorySaver())
    result = graph.invoke(
        {
            "job_id": JOB,
            "graph": "monthly_report",
            "household_id": HOUSEHOLD,
            "child_id": CHILD,
            "month": "2026-10",
            "as_of": "2026-10-15",
        },
        {"configurable": {"thread_id": JOB}},
    )["result"]
    assert result["data_source"] == "mock"
    assert result["basis"] == "recorded_meals"
    assert result["complete"] is False and result["end_date"] == date(2026, 10, 15).isoformat()
    assert result["dinner"]["confirmed_meals"] > 0
    assert result["dinner"]["unconfirmed_meals"] > 0
    assert result["next_month_menus"] == []
    assert result["next_month_note"] == "allergy_unconfirmed"


def test_corrupt_profile_returns_safe_report_data_error(monkeypatch):
    user = authenticated("parent")
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(monthly_reports, "open_mysql", lambda: nullcontext("db"))
    monkeypatch.setattr(
        monthly_reports,
        "start_monthly_report",
        Mock(side_effect=monthly_reports.ReportProfileInvalid("private field")),
    )
    publish = Mock()
    monkeypatch.setattr(monthly_reports, "publish_job", publish)
    with TestClient(app) as client:
        response = client.post(
            ROUTE, json={"child_id": CHILD, "month": "2026-10", "data_source": "demo_30d"}
        )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "REPORT_DATA_INVALID"
    assert response.headers["Cache-Control"] == "no-store"
    assert "private field" not in response.text
    publish.assert_not_called()
