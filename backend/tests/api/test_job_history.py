from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api import jobs, main
from app.jobs.status import public_job_snapshot


def test_history_scopes_list_and_uses_last_returned_row_as_cursor(monkeypatch):
    household = str(uuid4())
    now = datetime(2026, 12, 3, tzinfo=UTC)
    first, second = str(uuid4()), str(uuid4())
    rows = [
        {
            "job_id": job_id,
            "graph": "dinner_plan",
            "status": "running",
            "version": 2,
            "result_status": None,
            "created_at": now,
            "updated_at": now,
            "result": {"private": True},
        }
        for job_id in (first, second)
    ]
    read = Mock(side_effect=[rows, rows[1:]])
    monkeypatch.setitem(
        main.app.dependency_overrides,
        jobs.get_authorized_household_ids,
        lambda: frozenset({household}),
    )
    monkeypatch.setattr(jobs, "open_mysql", nullcontext)
    monkeypatch.setattr(jobs, "list_mysql_jobs", read)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    params = {"limit": 1, "graph": "dinner_plan", "status": "running"}
    path = f"/v1/households/{household}/jobs"
    with TestClient(main.app) as client:
        assert client.get(f"/v1/households/{uuid4()}/jobs").status_code == 404
        assert client.get(path, params={"cursor": "invalid"}).status_code == 422
        read.assert_not_called()
        response = client.get(path, params=params)
        page = response.json()
        assert response.headers["Cache-Control"] == "no-store"
        assert page["items"][0]["job_id"] == first
        assert "result" not in page["items"][0]
        response = client.get(path, params={**params, "cursor": page["next_cursor"]})
        assert response.json()["next_cursor"] is None

    assert read.call_args.args[1] == household
    assert read.call_args.kwargs == {
        "graph": "dinner_plan",
        "status": "running",
        "limit": 2,
        "before": (now.replace(tzinfo=None), first),
        "include_monthly_reports": False,
    }


def test_snapshot_hides_internal_details_and_keeps_confirmation_fields():
    fields = {"product_id": "product", "label_hash": "hash", "allowed": ["label_checked_ok"]}
    pending = {"items": [{**fields, "confirmed_by": {"id": "internal"}}]}
    result = {"details": {"issues": [{"source": "internal"}], "reason": "held"}}
    snapshot = public_job_snapshot({"pending_input": pending, "result": result}, is_parent=False)

    assert snapshot["pending_input"] == {"items": [fields]}
    assert snapshot["result"] == {"details": {"reason": "held", "issues": []}}
    assert pending["items"][0]["confirmed_by"] == {"id": "internal"}
    assert result["details"]["issues"]


def test_lookup_uses_role_in_requested_household(monkeypatch):
    from app.api.auth import AuthenticatedUser, get_authenticated_user
    from app.auth.membership_reader import HouseholdMembership

    household, another, job_id, user_id = (str(uuid4()) for _ in range(4))
    result = {
        "details": {
            "issues": [
                {
                    "code": "allergen_hit",
                    "message": "대두",
                    "rule": "allergy",
                    "target": {"ingredient_id": "soy_sauce", "allergens": ["soybean"]},
                },
                {"code": "appliance_unavailable", "message": "필요한 가전 없음"},
            ],
            "needs_confirmation": [
                {"type": "allergy_unknown", "allergen": "soybean", "member_alias": "private"}
            ],
        }
    }
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(jobs, "open_mysql", nullcontext)
    monkeypatch.setattr(
        jobs,
        "read_mysql_job_summary",
        Mock(return_value={"graph": "dinner_plan", "pending_input": None, "result": result}),
    )
    with TestClient(main.app) as client:
        for role in ("member", "parent"):
            user = AuthenticatedUser(
                user_id,
                frozenset({household, another}),
                (HouseholdMembership(household, role), HouseholdMembership(another, "parent")),
            )
            monkeypatch.setitem(main.app.dependency_overrides, get_authenticated_user, lambda: user)
            response = client.get(f"/v1/households/{household}/jobs/{job_id}")
            assert response.status_code == 200
            details = response.json()["result"]["details"]
            if role == "parent":
                assert details["issues"][0] == {
                    "code": "allergen_hit",
                    "message": "대두",
                    "target": {"ingredient_id": "soy_sauce"},
                }
                assert details["needs_confirmation"] == result["details"]["needs_confirmation"]
            else:
                assert details["issues"] == [
                    {"code": "appliance_unavailable", "message": "필요한 가전이 없어요."}
                ]
                assert details["needs_confirmation"] == []
                assert "soybean" not in response.text
                assert "대두" not in response.text


def test_parent_only_stock_hints_in_a5_pending_snapshot():
    pending = {
        "type": "confirm_ingredients",
        "stock_status": "ok",
        "known": [{"ingredient_id": "egg", "stock": {"state": "recent"}}],
        "items": [{"ingredient_id": "tofu", "stock": {"state": "stale"}}],
        "photo_option": True,
    }
    rows = [{"presence_reason": "stock_recent"}, {"presence_reason": "parent_confirmed"}]
    snapshot = {"pending_input": pending, "result": {"ingredients": rows}}

    assert public_job_snapshot(snapshot, is_parent=True)["pending_input"] == pending
    assert public_job_snapshot(snapshot, is_parent=True)["result"]["ingredients"] == rows
    assert public_job_snapshot(snapshot, is_parent=False)["result"]["ingredients"] == [
        {},
        {"presence_reason": "parent_confirmed"},
    ]
    assert public_job_snapshot(snapshot, is_parent=False)["pending_input"] == {
        "type": "confirm_ingredients",
        "items": [{"ingredient_id": "tofu"}],
        "photo_option": True,
    }


def test_finished_stock_scan_reaches_the_parent_unchanged_and_is_hidden_from_members(monkeypatch):
    from app.api.auth import AuthenticatedUser, get_authenticated_user
    from app.auth.membership_reader import HouseholdMembership
    from app.jobs.status import JobRecord, job_to_api_summary

    household, job_id, user_id = (str(uuid4()) for _ in range(3))
    result = {
        "status": "ok",
        "basis": "photo_suggestion",
        "recognized": [
            {"ingredient_id": "egg", "name": "달걀", "seen_as": "계란", "status": "confirmed"}
        ],
        "unmatched": [
            {
                "name": "잼",
                "status": "uncertain",
                "suggestions": [{"ingredient_id": "jam", "name": "딸기잼"}],
            }
        ],
    }
    summary = job_to_api_summary(
        JobRecord(
            job_id=job_id,
            household_id=household,
            graph="stock_scan",
            status="done",
            version=1,
            pending=None,
            result_status="ok",
            result=result,
        )
    )
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(jobs, "open_mysql", nullcontext)
    monkeypatch.setattr(jobs, "read_mysql_job_summary", Mock(return_value=summary))
    with TestClient(main.app) as client:
        for role in ("parent", "member"):
            user = AuthenticatedUser(
                user_id, frozenset({household}), (HouseholdMembership(household, role),)
            )
            monkeypatch.setitem(main.app.dependency_overrides, get_authenticated_user, lambda: user)
            response = client.get(f"/v1/households/{household}/jobs/{job_id}")
            if role == "parent":
                body = response.json()
                assert (body["status"], body["result_status"]) == ("completed", "ok")
                assert body["result"] == result
            else:
                assert response.status_code == 404
