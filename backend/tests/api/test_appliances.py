"""Oven API: real HTTP to the team mock, failures, double taps and parent-only access."""

import json
import socket
import threading
import time
from contextlib import nullcontext
from hashlib import sha256
from unittest.mock import Mock
from urllib.request import Request
from uuid import uuid4

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.api import appliances, thinq_mock
from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.main import app
from app.planning.oven_menus import plan_uses_oven
from app.tools import thinq_oven

HOUSEHOLD, PLAN, USER = uuid4(), uuid4(), uuid4()
BASE = f"/v1/households/{HOUSEHOLD}"
ROUTE = f"{BASE}/dinner-plans/{PLAN}/oven-preheat"
OVEN_MENU = {"menu_id": "F0873", "version": 1, "name": "고등어구이"}
STOVE_MENU = {"menu_id": "C001", "version": 1, "name": "닭고기 채소볶음"}


@pytest.fixture(autouse=True)
def clean_oven(monkeypatch):
    for name in ("BASE_URL", "DEVICE_ID", "PAT_FILE", "API_KEY"):
        monkeypatch.delenv(f"ONEEAT_THINQ_{name}", raising=False)
    for name in ("FAULT", "PREHEAT_SECONDS"):
        monkeypatch.delenv(f"ONEEAT_THINQ_MOCK_{name}", raising=False)
    thinq_mock._preheat_started.clear()


@pytest.fixture(scope="module")
def mock_server():
    """The API on a real port, so the oven client goes through a socket."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    yield f"http://127.0.0.1:{port}{thinq_oven.MOCK_PREFIX}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def sent(monkeypatch, mock_server):
    """Requests the oven client really sent to the mock server."""
    monkeypatch.setenv("ONEEAT_THINQ_BASE_URL", mock_server)
    requests: list[Request] = []
    real_open = thinq_oven._open

    def spy(request, timeout):
        requests.append(request)
        return real_open(request, timeout=timeout)

    monkeypatch.setattr(thinq_oven, "_open", spy)
    return requests


@pytest.fixture
def receipts(monkeypatch):
    """Idempotency rows and the plan store, with MySQL's rollback behaviour."""
    plan = {"plan_id": str(PLAN), "status": "approved", "menu": dict(OVEN_MENU)}
    saved: dict = {}
    lock = threading.Lock()

    class Connection:
        def begin(self):
            lock.acquire()
            self.before = dict(saved)

        def commit(self):
            lock.release()

        def rollback(self):
            saved.clear()
            saved.update(self.before)
            lock.release()

        def cursor(self):
            return Mock()

    def claim(_, scope, fingerprint):
        return saved.setdefault(scope, (fingerprint, None))

    def save(_, scope, result):
        saved[scope] = (saved[scope][0], json.dumps(result))

    monkeypatch.setattr(appliances, "open_mysql", lambda: nullcontext(Connection()))
    monkeypatch.setattr(appliances, "claim_request_key", claim)
    monkeypatch.setattr(appliances, "save_request_result", save)
    monkeypatch.setattr(
        appliances,
        "read_dinner_plan",
        lambda _, household, plan_id: plan if (household, plan_id) == _ids() else None,
    )
    return plan, saved


def _ids():
    return str(HOUSEHOLD), str(PLAN)


def set_role(monkeypatch, role):
    user = AuthenticatedUser(
        str(USER), frozenset({str(HOUSEHOLD)}), (HouseholdMembership(str(HOUSEHOLD), role),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)


@pytest.fixture
def parent(monkeypatch):
    set_role(monkeypatch, "parent")
    with TestClient(app) as client:
        yield client


def press(client, key=None, route=ROUTE):
    return client.post(route, headers={"Idempotency-Key": str(key or uuid4())})


def test_press_sends_lg_format_http_request_and_state_follows(parent, receipts, sent, monkeypatch):
    assert parent.get(f"{BASE}/appliances/oven").json() == {
        "state": "INITIAL",
        "source": "team_mock",
    }
    sent.clear()

    response = press(parent)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert (body["status"], body["source"]) == ("requested", "team_mock")
    assert body["plan_id"] == str(PLAN)
    [request] = sent
    assert request.get_method() == "POST"
    assert request.full_url.endswith(f"/devices/mock-oven-{HOUSEHOLD}/control")
    assert json.loads(request.data) == {
        "location": {"locationName": "OVEN"},
        "operation": {"ovenOperationMode": "PREHEATING"},
    }
    headers = {name.lower(): value for name, value in request.header_items()}
    assert len(headers["x-message-id"]) == 22
    assert headers["x-country"] == "KR"
    assert headers["x-conditional-control"] == "true"

    assert parent.get(f"{BASE}/appliances/oven").json()["state"] == "PREHEATING"
    monkeypatch.setenv("ONEEAT_THINQ_MOCK_PREHEAT_SECONDS", "0.001")
    time.sleep(0.01)
    assert parent.get(f"{BASE}/appliances/oven").json()["state"] == "PREHEATING_IS_DONE"


def test_double_tap_sends_one_command(parent, receipts, sent):
    key = uuid4()
    answers = []
    taps = [
        threading.Thread(target=lambda: answers.append(press(parent, key).json())) for _ in range(2)
    ]
    for tap in taps:
        tap.start()
    for tap in taps:
        tap.join()
    assert answers[0] == answers[1] == press(parent, key).json()
    assert len(sent) == 1


def test_same_key_for_another_plan_is_a_conflict(parent, receipts, sent):
    key = uuid4()
    press(parent, key)
    other = press(parent, key, f"{BASE}/dinner-plans/{uuid4()}/oven-preheat")
    assert (other.status_code, other.json()["error"]["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    assert len(sent) == 1


@pytest.mark.parametrize(
    ("fault", "status", "code"),
    [
        ("timeout", 504, "OVEN_TIMEOUT"),
        ("2209", 504, "OVEN_TIMEOUT"),
        ("2301", 409, "OVEN_REMOTE_CONTROL_OFF"),
        ("2302", 409, "OVEN_STATE_CONFLICT"),
        ("1103", 503, "OVEN_UNAVAILABLE"),
    ],
)
def test_failure_is_reported_and_the_same_key_can_retry(
    parent, receipts, sent, monkeypatch, caplog, fault, status, code
):
    _, saved = receipts
    monkeypatch.setattr(thinq_oven, "TIMEOUT_SECONDS", 0.2)
    monkeypatch.setenv("ONEEAT_THINQ_MOCK_FAULT", fault)
    key = uuid4()

    failed = press(parent, key)
    assert (failed.status_code, failed.json()["error"]["code"]) == (status, code)
    assert saved == {}
    assert parent.get(f"{BASE}/appliances/oven").json()["error"]["code"] == code
    assert thinq_oven.MOCK_TOKEN not in caplog.text

    monkeypatch.delenv("ONEEAT_THINQ_MOCK_FAULT")
    monkeypatch.setattr(thinq_oven, "TIMEOUT_SECONDS", 5)
    assert press(parent, key).json()["status"] == "requested"


def test_unreachable_oven_is_503(parent, receipts, monkeypatch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("ONEEAT_THINQ_BASE_URL", f"http://127.0.0.1:{port}/mock/thinq")
    response = press(parent)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "OVEN_UNAVAILABLE")


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"status": "substitute"}, 409, "OVEN_PLAN_NOT_APPROVED"),
        ({"menu": STOVE_MENU}, 409, "OVEN_NOT_USED"),
        ({"menu": {**OVEN_MENU, "version": 999}}, 409, "OVEN_NOT_USED"),
    ],
)
def test_oven_is_not_called_for_an_unsuitable_plan(parent, receipts, sent, change, status, code):
    plan, _ = receipts
    plan.update(change)
    response = press(parent)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert sent == []


def test_unknown_plan_and_missing_key_do_not_call_the_oven(parent, receipts, sent):
    assert press(parent, route=f"{BASE}/dinner-plans/{uuid4()}/oven-preheat").status_code == 404
    assert parent.post(ROUTE).status_code == 422
    assert sent == []


def test_member_can_look_but_cannot_preheat(monkeypatch, receipts, sent):
    set_role(monkeypatch, "member")
    with TestClient(app) as client:
        assert client.get(f"{BASE}/appliances").json() == {
            "oven": {"preheat_supported": True, "source": "team_mock"}
        }
        assert press(client).status_code == 403
        assert sent == []
        assert client.get(f"{BASE}/appliances/oven").status_code == 200
        assert client.get(f"/v1/households/{uuid4()}/appliances/oven").status_code == 404


def test_receipt_saved_before_the_app_was_connected_is_replayed(parent, receipts, sent):
    _, saved = receipts
    key, preheat_id = uuid4(), str(uuid4())
    old = {
        "preheat_id": preheat_id,
        "plan_id": str(PLAN),
        "status": "simulated",
        "source": "team_mock",
    }
    scope = (str(USER), str(HOUSEHOLD), appliances.PREHEAT_PATH, str(key))
    saved[scope] = (sha256(PLAN.bytes).digest(), json.dumps(old))
    assert press(parent, key).json() == old
    assert sent == []


def test_mock_is_hidden_from_everyone_but_this_server():
    with TestClient(app) as client:
        for headers in ({}, {"Authorization": "Bearer guess"}):
            response = client.get("/mock/thinq/devices/x/state", headers=headers)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "NOT_FOUND"
        assert not any("/mock/" in path for path in client.get("/openapi.json").json()["paths"])


def test_lg_host_uses_the_configured_device_and_only_then_the_pat(monkeypatch, tmp_path):
    pat = tmp_path / "pat"
    pat.write_text("test-pat\n")
    monkeypatch.setenv("ONEEAT_THINQ_PAT_FILE", str(pat))
    monkeypatch.setenv("ONEEAT_THINQ_DEVICE_ID", "virtual-oven")
    monkeypatch.setenv("ONEEAT_THINQ_API_KEY", "test-api-key")
    opened = []

    def fake_open(request, timeout):
        opened.append(request)
        response = Mock()
        response.read.return_value = b'{"messageId": "m", "timestamp": "t", "response": {}}'
        return nullcontext(response)

    monkeypatch.setattr(thinq_oven, "_open", fake_open)
    for host in (
        "https://api-kic.lgthinq.com",
        "http://api-kic.lgthinq.com",
        "https://api-kic.lgthinq.com.example",
    ):
        monkeypatch.setenv("ONEEAT_THINQ_BASE_URL", host)
        thinq_oven.start_preheat(str(HOUSEHOLD))
    lg, plain_http, lookalike = opened
    assert lg.full_url == "https://api-kic.lgthinq.com/devices/virtual-oven/control"
    assert lg.get_header("Authorization") == "Bearer test-pat"
    for request in (plain_http, lookalike):
        assert "test-pat" not in request.get_header("Authorization")

    monkeypatch.setenv("ONEEAT_THINQ_BASE_URL", "https://api-kic.lgthinq.com")
    assert thinq_oven.oven_source() == "thinq_virtual"
    pat.unlink()
    with pytest.raises(thinq_oven.OvenError, match="NOT_CONFIGURED"):
        thinq_oven.start_preheat(str(HOUSEHOLD))


@pytest.mark.parametrize(
    ("menu_id", "version", "expected"),
    [
        ("F0873", 1, True),  # preheats the oven in its steps
        ("F0979", 2, True),  # bakes in the finishing steps
        ("C009", 1, True),  # oven is an optional appliance
        ("C001", 1, False),
        ("F3077", 1, False),  # only an oven-proof dish
    ],
)
def test_oven_menus_come_from_the_recipe(menu_id, version, expected):
    plan = {"status": "approved", "menu": {"menu_id": menu_id, "version": version}}
    assert plan_uses_oven(plan) is expected
    assert plan_uses_oven({**plan, "status": "substitute"}) is False
