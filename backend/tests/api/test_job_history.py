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
    }


def test_snapshot_hides_internal_details_and_keeps_confirmation_fields():
    fields = {"product_id": "product", "label_hash": "hash", "allowed": ["label_checked_ok"]}
    pending = {"items": [{**fields, "confirmed_by": {"id": "internal"}}]}
    result = {"details": {"issues": [{"source": "internal"}], "reason": "held"}}
    snapshot = public_job_snapshot({"pending_input": pending, "result": result})

    assert snapshot["pending_input"] == {"items": [fields]}
    assert snapshot["result"] == {"details": {"reason": "held"}}
    assert pending["items"][0]["confirmed_by"] == {"id": "internal"}
    assert result["details"]["issues"]
