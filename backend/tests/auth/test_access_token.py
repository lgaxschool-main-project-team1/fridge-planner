from datetime import UTC, datetime

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.auth.access_token import AccessTokenService, InvalidAccessToken

SIGNING_KEY = b"a" * 32
ISSUER = "oneeat-test"
USER_ID = "f596e11a-86e4-49f5-a0f9-20ef4737be7e"


def test_issue_and_verify_access_token():
    service = AccessTokenService(SIGNING_KEY, issuer=ISSUER)

    assert service.verify(service.issue(USER_ID)) == USER_ID


@pytest.mark.parametrize(
    "case", ["wrong-key", "wrong-type", "unsigned", "expired", "wrong-audience", "wrong-issuer"]
)
def test_verify_rejects_invalid_access_token(case):
    service = AccessTokenService(SIGNING_KEY, issuer=ISSUER)
    now = int(datetime.now(UTC).timestamp())
    claims = {
        "iss": "another-issuer" if case == "wrong-issuer" else ISSUER,
        "aud": "another-audience" if case == "wrong-audience" else "oneeat-api",
        "sub": USER_ID,
        "iat": now - 60,
        "exp": now - 1 if case == "expired" else now + 60,
        "jti": "test-token",
    }
    token = jwt.encode(
        claims,
        None if case == "unsigned" else b"b" * 32 if case == "wrong-key" else SIGNING_KEY,
        algorithm="none" if case == "unsigned" else "HS256",
        headers={"typ": "JWT" if case == "wrong-type" else "at+jwt"},
    )

    with pytest.raises(InvalidAccessToken):
        service.verify(token)


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid-token"}])
def test_me_rejects_missing_or_invalid_access_token(headers, monkeypatch, tmp_path):
    key_file = tmp_path / "jwt.key"
    key_file.write_bytes(SIGNING_KEY)
    monkeypatch.setenv("ONEEAT_JWT_KEY_FILE", str(key_file))
    monkeypatch.setenv("ONEEAT_JWT_ISSUER", ISSUER)

    with TestClient(app) as client:
        response = client.get("/v1/me", headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
