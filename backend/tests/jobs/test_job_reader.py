import json
from contextlib import contextmanager
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pymysql.err import OperationalError

from app.api import jobs, main
from app.jobs import reader as job_reader
from app.jobs.reader import read_mysql_job_summary

JOB_ID = "123e4567-e89b-42d3-a456-426614174000"


class FakeCursor:
    def __init__(self, row):
        self._row = row
        self.executed = []
        self.closed = False

    def execute(self, sql, params):
        self.executed.append((sql, params))

    def fetchone(self):
        return self._row

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, row=None):
        self.cursor_obj = FakeCursor(row)

    def cursor(self):
        return self.cursor_obj


def row(**override):
    values = {
        "id": JOB_ID,
        "graph": "dinner_plan",
        "status": "done",
        "version": 3,
        "pending_type": None,
        "pending_payload": None,
        "result_status": "held",
        "result": None,
    }
    values.update(override)
    return tuple(values.values())


def test_job_is_read_by_id_and_household():
    connection = FakeConnection(row())

    summary = read_mysql_job_summary(connection, JOB_ID, "home-1")

    sql, params = connection.cursor_obj.executed[0]
    assert params == (JOB_ID, "home-1")
    assert "household_id = %s" in sql
    assert connection.cursor_obj.closed
    assert summary["job_id"] == JOB_ID
    assert summary["status"] == "completed"
    assert summary["version"] == 3
    assert summary["result_status"] == "held"


@pytest.mark.parametrize(
    "bad_id",
    [
        "job-1",
        "",
        "123e4567e89b42d3a456426614174000",
        "{" + JOB_ID + "}",
        "한글" * 20,
    ],
    ids=["not-uuid", "empty", "no-hyphens", "braces", "non-ascii"],
)
def test_malformed_job_id_is_not_found_without_a_query(bad_id):
    connection = FakeConnection(row())

    assert read_mysql_job_summary(connection, bad_id, "home-1") is None
    assert connection.cursor_obj.executed == []


def test_uppercase_uuid_is_queried_exactly_as_given():
    upper = JOB_ID.upper()
    connection = FakeConnection(row(id=upper))

    summary = read_mysql_job_summary(connection, upper, "home-1")

    assert connection.cursor_obj.executed[0][1] == (upper, "home-1")
    assert summary["job_id"] == upper


def test_missing_job_returns_none():
    assert read_mysql_job_summary(FakeConnection(None), JOB_ID, "home-1") is None


@pytest.mark.parametrize(
    ("stored", "api"),
    [
        ("queued", "queued"),
        ("running", "running"),
        ("resuming", "running"),
        ("waiting", "needs_input"),
        ("done", "completed"),
        ("failed", "failed"),
        ("expired", "expired"),
    ],
)
def test_stored_status_maps_to_api_status(stored, api):
    summary = read_mysql_job_summary(FakeConnection(row(status=stored)), JOB_ID, "home-1")
    assert summary["status"] == api


def test_unknown_stored_status_is_not_hidden():
    with pytest.raises(KeyError):
        read_mysql_job_summary(FakeConnection(row(status="paused")), JOB_ID, "home-1")


@pytest.mark.parametrize(
    "payload",
    ['{"options": [{"id": "spicy"}]}', {"options": [{"id": "spicy"}]}],
    ids=["json-text", "dict"],
)
def test_pending_and_result_reach_the_shared_conversion(payload, monkeypatch):
    seen = []
    monkeypatch.setattr(
        job_reader, "job_to_api_summary", lambda job: seen.append(job) or {"ok": True}
    )
    connection = FakeConnection(
        row(
            status="waiting",
            pending_type="choose_alternative",
            pending_payload=payload,
            result='{"reason": "x"}',
        )
    )

    read_mysql_job_summary(connection, JOB_ID, "home-1")

    (job,) = seen
    assert job.status == "waiting"
    assert job.household_id == "home-1"
    assert job.pending == {"options": [{"id": "spicy"}], "kind": "choose_alternative"}
    assert job.result == {"reason": "x"}


def test_pending_kind_comes_from_the_column_not_the_payload(monkeypatch):
    seen = []
    monkeypatch.setattr(job_reader, "job_to_api_summary", lambda job: seen.append(job) or {})
    connection = FakeConnection(
        row(status="waiting", pending_type="approve_plan", pending_payload={"kind": "forged"})
    )

    read_mysql_job_summary(connection, JOB_ID, "home-1")

    assert seen[0].pending["kind"] == "approve_plan"


def test_waiting_job_exposes_pending_input_and_result_like_the_ledger():
    connection = FakeConnection(
        row(
            status="waiting",
            pending_type="choose_alternative",
            pending_payload='{"options": [{"id": "spicy"}]}',
            result_status=None,
        )
    )

    summary = read_mysql_job_summary(connection, JOB_ID, "home-1")

    assert summary["status"] == "needs_input"
    assert summary["pending_input"] == {
        "type": "choose_alternative",
        "options": [{"id": "spicy"}],
    }
    assert summary["result"] is None


def test_done_job_has_no_pending_input_even_if_a_payload_is_stored():
    connection = FakeConnection(
        row(status="done", pending_type="approve_plan", pending_payload={}, result='{"a": 1}')
    )

    summary = read_mysql_job_summary(connection, JOB_ID, "home-1")

    assert summary["pending_input"] is None
    assert summary["result"] == {"a": 1}


def test_json_column_must_hold_an_object():
    connection = FakeConnection(row(result=json.dumps(["not", "an", "object"])))
    with pytest.raises(ValueError):
        read_mysql_job_summary(connection, JOB_ID, "home-1")


# --- API switch: ONEEAT_JOB_READER=mysql ---


@pytest.fixture
def mysql_client(monkeypatch):
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setitem(
        main.app.dependency_overrides,
        jobs.get_authorized_household_ids,
        lambda: frozenset({"home-1"}),
    )
    with TestClient(main.app) as client:
        yield client


def use_connection(monkeypatch, connection=None, error=None):
    opened = []

    @contextmanager
    def fake_open():
        opened.append(True)
        if error is not None:
            raise error
        yield connection

    monkeypatch.setattr(jobs, "open_mysql", fake_open)
    return opened


def test_mysql_reader_serves_the_job(mysql_client, monkeypatch):
    use_connection(monkeypatch, FakeConnection(row()))

    response = mysql_client.get(f"/v1/households/home-1/jobs/{JOB_ID}")

    assert response.status_code == 200
    assert response.json()["job_id"] == JOB_ID
    assert response.json()["status"] == "completed"


def test_mysql_reader_missing_job_is_404(mysql_client, monkeypatch):
    use_connection(monkeypatch, FakeConnection(None))

    response = mysql_client.get(f"/v1/households/home-1/jobs/{JOB_ID}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_other_household_never_reaches_the_database(mysql_client, monkeypatch):
    opened = use_connection(monkeypatch, FakeConnection(row()))

    response = mysql_client.get(f"/v1/households/home-2/jobs/{JOB_ID}")

    assert response.status_code == 404
    assert opened == []


def test_store_outage_is_503_without_details(mysql_client, monkeypatch):
    use_connection(monkeypatch, error=OperationalError(2003, "secret-host unreachable"))

    response = mysql_client.get(f"/v1/households/home-1/jobs/{JOB_ID}")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "JOB_STORE_UNAVAILABLE"
    assert "secret-host" not in response.text


def test_reader_switch_is_off_by_default(monkeypatch):
    monkeypatch.delenv("ONEEAT_JOB_READER", raising=False)
    monkeypatch.setitem(
        main.app.dependency_overrides,
        jobs.get_authorized_household_ids,
        lambda: frozenset({"home-1"}),
    )
    opened = use_connection(monkeypatch, FakeConnection(row()))

    with TestClient(main.app) as client:
        response = client.get(f"/v1/households/home-1/jobs/{JOB_ID}")

    assert response.status_code == 404
    assert opened == []


@pytest.mark.parametrize("photo_remaining", [True, False])
def test_schedule_cleanup_status_reflects_current_photo_state(photo_remaining):
    image_id = "123e4567-e89b-42d3-a456-426614174001"
    result = {
        "status": "held",
        "reason": "schedule_unreadable",
        "cleanup_status": "queued",
        "cleanup_pending_image_ids": ["invalid", image_id],
    }
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.side_effect = [
        row(graph="school_meal", result=json.dumps(result)),
        (1,) if photo_remaining else None,
    ]

    summary = read_mysql_job_summary(connection, JOB_ID, "home-1")

    assert summary["version"] == 3
    assert summary["result"] == (
        result
        if photo_remaining
        else {**result, "cleanup_status": "completed", "cleanup_pending_image_ids": []}
    )
    sql, params = cursor.execute.call_args.args
    assert "image_type='meal_schedule'" in sql
    assert "status <> 'deleted'" in sql
    assert params == ("home-1", (image_id,))
