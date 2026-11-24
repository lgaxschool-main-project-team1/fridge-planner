import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from pymysql.err import OperationalError

from app import main
from app.mysql_job_reader import read_mysql_job_summary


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
        "id": "job-1",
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

    summary = read_mysql_job_summary(connection, "job-1", "home-1")

    sql, params = connection.cursor_obj.executed[0]
    assert params == ("job-1", "home-1")
    assert "household_id = %s" in sql
    assert connection.cursor_obj.closed
    assert summary["job_id"] == "job-1"
    assert summary["status"] == "completed"
    assert summary["version"] == 3
    assert summary["result_status"] == "held"


def test_missing_job_returns_none():
    assert read_mysql_job_summary(FakeConnection(None), "job-1", "home-1") is None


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
    summary = read_mysql_job_summary(FakeConnection(row(status=stored)), "job-1", "home-1")
    assert summary["status"] == api


def test_unknown_stored_status_is_not_hidden():
    with pytest.raises(KeyError):
        read_mysql_job_summary(FakeConnection(row(status="paused")), "job-1", "home-1")


@pytest.mark.parametrize(
    "payload",
    ['{"options": [{"id": "spicy"}]}', {"options": [{"id": "spicy"}]}],
    ids=["json-text", "dict"],
)
def test_json_columns_accept_text_and_dict(payload):
    connection = FakeConnection(
        row(status="waiting", pending_type="choose_alternative", pending_payload=payload)
    )
    summary = read_mysql_job_summary(connection, "job-1", "home-1")
    assert summary["status"] == "needs_input"


def test_json_column_must_hold_an_object():
    connection = FakeConnection(row(result=json.dumps(["not", "an", "object"])))
    with pytest.raises(ValueError):
        read_mysql_job_summary(connection, "job-1", "home-1")


# --- API switch: ONEIT_JOB_READER=mysql ---


@pytest.fixture
def mysql_client(monkeypatch):
    monkeypatch.setenv("ONEIT_JOB_READER", "mysql")
    monkeypatch.setitem(
        main.app.dependency_overrides,
        main.get_authorized_household_ids,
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

    monkeypatch.setattr(main, "open_local_mysql", fake_open)
    return opened


def test_mysql_reader_serves_the_job(mysql_client, monkeypatch):
    use_connection(monkeypatch, FakeConnection(row()))

    response = mysql_client.get("/v1/households/home-1/jobs/job-1")

    assert response.status_code == 200
    assert response.json()["job_id"] == "job-1"
    assert response.json()["status"] == "completed"


def test_mysql_reader_missing_job_is_404(mysql_client, monkeypatch):
    use_connection(monkeypatch, FakeConnection(None))

    response = mysql_client.get("/v1/households/home-1/jobs/job-1")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_other_household_never_reaches_the_database(mysql_client, monkeypatch):
    opened = use_connection(monkeypatch, FakeConnection(row()))

    response = mysql_client.get("/v1/households/home-2/jobs/job-1")

    assert response.status_code == 404
    assert opened == []


def test_store_outage_is_503_without_details(mysql_client, monkeypatch):
    use_connection(monkeypatch, error=OperationalError(2003, "secret-host unreachable"))

    response = mysql_client.get("/v1/households/home-1/jobs/job-1")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "JOB_STORE_UNAVAILABLE"
    assert "secret-host" not in response.text


def test_reader_switch_is_off_by_default(monkeypatch):
    monkeypatch.delenv("ONEIT_JOB_READER", raising=False)
    monkeypatch.setitem(
        main.app.dependency_overrides,
        main.get_authorized_household_ids,
        lambda: frozenset({"home-1"}),
    )
    opened = use_connection(monkeypatch, FakeConnection(row()))

    with TestClient(main.app) as client:
        response = client.get("/v1/households/home-1/jobs/missing")

    assert response.status_code == 404
    assert opened == []
