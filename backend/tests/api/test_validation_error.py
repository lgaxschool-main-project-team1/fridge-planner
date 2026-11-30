from uuid import UUID

from fastapi.testclient import TestClient

from app.api.main import app


def test_kakao_validation_error_does_not_echo_input():
    fake_id_token = "test-token-must-not-appear"
    invalid_nonce = "test-nonce-must-not-appear"

    with TestClient(app) as client:
        response = client.post(
            "/v1/auth/kakao",
            json={
                "id_token": [fake_id_token],
                "nonce": invalid_nonce,
            },
        )

    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    assert fake_id_token not in response.text
    assert invalid_nonce not in response.text

    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert set(error) == {"code", "message", "request_id"}
    assert error["code"] == "VALIDATION_ERROR"
    assert error["message"] == "요청 형식을 확인해 주세요."
    assert UUID(error["request_id"]).version == 4
