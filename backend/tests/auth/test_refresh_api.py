from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.api import auth
from app.api.main import app
from app.auth.access_token import AccessTokenService
from app.auth.refresh_store import InvalidRefreshToken, RefreshResult, _successor

SIGNING_KEY = b"a" * 32
ISSUER = "oneeat-test"
USER_ID = "f596e11a-86e4-49f5-a0f9-20ef4737be7e"
TOKEN = "A" * 43
NEXT_TOKEN = "B" * 43


@pytest.fixture
def tokens(monkeypatch):
    service = AccessTokenService(SIGNING_KEY, issuer=ISSUER)
    monkeypatch.setattr(auth, "_configured_access_tokens", lambda: service)

    @contextmanager
    def fake_mysql():
        yield object()

    monkeypatch.setattr(auth, "open_mysql", fake_mysql)
    return service


def test_refresh_returns_new_access_and_refresh_tokens(monkeypatch, tokens):
    seen = {}

    def rotate(_connection, token, *, rotation_key):
        seen["token"] = token
        seen["key"] = rotation_key
        return RefreshResult(user_id=USER_ID, refresh_token=NEXT_TOKEN)

    monkeypatch.setattr(auth, "rotate_refresh_token", rotate)

    with TestClient(app) as client:
        response = client.post("/v1/auth/refresh", json={"refresh_token": TOKEN})

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert tokens.verify(body["access_token"]) == USER_ID
    assert body["refresh_token"] == NEXT_TOKEN
    assert body["expires_in"] == 900
    assert seen["token"] == TOKEN
    # The rotation key is derived from, but not equal to, the JWT signing key.
    assert seen["key"] == tokens.refresh_rotation_key() != SIGNING_KEY


def test_rejected_refresh_returns_401_without_echoing_token(monkeypatch, tokens):
    def rotate(*_args, **_kwargs):
        raise InvalidRefreshToken("replayed")

    monkeypatch.setattr(auth, "rotate_refresh_token", rotate)

    with TestClient(app) as client:
        response = client.post("/v1/auth/refresh", json={"refresh_token": TOKEN})

    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == "REFRESH_REJECTED"
    assert TOKEN not in response.text


@pytest.mark.parametrize("body", [{}, {"refresh_token": "short"}, {"refresh_token": TOKEN, "x": 1}])
def test_refresh_rejects_malformed_body_without_echoing_input(body):
    with TestClient(app) as client:
        response = client.post("/v1/auth/refresh", json=body)

    assert response.status_code == 422
    assert "short" not in response.text


def test_refresh_store_outage_is_503(monkeypatch, tokens):
    @contextmanager
    def unavailable():
        raise OSError("down")
        yield

    monkeypatch.setattr(auth, "open_mysql", unavailable)

    with TestClient(app) as client:
        response = client.post("/v1/auth/refresh", json={"refresh_token": TOKEN})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AUTH_UNAVAILABLE"


def test_logout_revokes_without_access_token(monkeypatch, tokens):
    revoked = []
    monkeypatch.setattr(auth, "revoke_refresh_session", lambda _c, token: revoked.append(token))

    with TestClient(app) as client:
        response = client.post("/v1/auth/logout", json={"refresh_token": TOKEN})

    assert response.status_code == 204
    assert response.headers["Cache-Control"] == "no-store"
    assert revoked == [TOKEN]


def test_successor_is_deterministic_per_key_and_fits_request_pattern():
    first = _successor(b"k" * 32, TOKEN)

    assert first == _successor(b"k" * 32, TOKEN)
    assert first != _successor(b"j" * 32, TOKEN)
    assert first != _successor(b"k" * 32, NEXT_TOKEN)
    auth.RefreshTokenRequest(refresh_token=first)
