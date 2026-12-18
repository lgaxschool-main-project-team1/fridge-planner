from contextlib import contextmanager

import pytest
from fastapi import Response
from fastapi.testclient import TestClient

from app.api import auth
from app.api.main import app
from app.auth import password_store
from app.auth.access_token import AccessTokenService
from app.auth.password_store import UsernameTaken, hash_password, verify_password

USER_ID = "f596e11a-86e4-49f5-a0f9-20ef4737be7e"
PASSWORD = "test-pass-12"


def test_password_hash_uses_distinct_salts():
    first = hash_password(PASSWORD)
    assert first != hash_password(PASSWORD)
    assert verify_password(PASSWORD, first)
    assert not verify_password("wrong", first)
    assert not verify_password(PASSWORD, None)
    assert not verify_password(PASSWORD, "scrypt-v1:bad:broken")


def test_signup_and_login_issue_sessions(monkeypatch):
    service = AccessTokenService(b"a" * 32, issuer="test")
    users = {}

    @contextmanager
    def fake_mysql():
        yield object()

    def register(_connection, name, password):
        if name in users:
            raise UsernameTaken
        users[name] = password
        return USER_ID

    def authenticate(_connection, name, password):
        return USER_ID if users.get(name) == password else None

    monkeypatch.setattr(auth, "open_mysql", fake_mysql)
    monkeypatch.setattr(auth, "_configured_access_tokens", lambda: service)
    monkeypatch.setattr(auth, "register_password_user", register)
    monkeypatch.setattr(auth, "authenticate_password_user", authenticate)
    monkeypatch.setattr(auth, "issue_refresh_session", lambda _connection, _user: "a" * 43)

    with TestClient(app) as client:
        base = "/v1/auth/password"
        data = {"username": "Test1", "password": PASSWORD}
        assert client.post(f"{base}/signup", json={**data, "password": "1234"}).status_code == 422
        # 가입 비밀번호는 8~12자
        assert client.post(f"{base}/signup", json={**data, "password": "a" * 7}).status_code == 422
        assert client.post(f"{base}/signup", json={**data, "password": "a" * 13}).status_code == 422
        for action in ("signup", "login"):
            response = client.post(f"{base}/{action}", json=data)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            assert service.verify(response.json()["access_token"]) == USER_ID
        assert client.post(f"{base}/signup", json=data).status_code == 409
        rejected = client.post(f"{base}/login", json={**data, "password": "wrong"})
        assert rejected.status_code == 401
        assert "wrong" not in rejected.text
        assert list(users) == ["test1"]


def test_busy_slots_reject_without_hashing(monkeypatch):
    monkeypatch.setattr(password_store, "_hash_slots", password_store.BoundedSemaphore(1))
    assert password_store._hash_slots.acquire(blocking=False)
    try:
        with pytest.raises(password_store.PasswordBusy):
            password_store.hash_password(PASSWORD)
        with pytest.raises(password_store.PasswordBusy):
            password_store.authenticate_password_user(None, "test1", PASSWORD)
    finally:
        password_store._hash_slots.release()


@pytest.mark.parametrize("identity", [None, (1,)])
def test_me_reads_kakao_link(monkeypatch, identity):
    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def execute(self, _sql, args):
            assert args == (USER_ID, auth.KAKAO_ISSUER)

        def fetchone(self):
            return identity

    class Connection:
        def cursor(self):
            return Cursor()

    @contextmanager
    def fake_mysql():
        yield Connection()

    monkeypatch.setattr(auth, "open_mysql", fake_mysql)
    result = auth.get_me(auth.AuthenticatedUser(USER_ID, frozenset()), Response())
    assert result.kakao_linked is (identity is not None)
