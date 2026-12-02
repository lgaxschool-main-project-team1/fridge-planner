from uuid import UUID

import pytest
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
    assert set(error) == {"code", "message", "request_id", "fields"}
    assert error["code"] == "VALIDATION_ERROR"
    assert error["message"] == "요청 형식을 확인해 주세요."
    assert UUID(error["request_id"]).version == 4

    assert {"loc": ["body", "id_token"], "type": "string_type"} in error["fields"]
    assert all(set(field) == {"loc", "type"} for field in error["fields"])


def test_unknown_input_name_is_not_exposed():
    with TestClient(app) as client:
        response = client.post(
            "/v1/households/home-1/dinner-plans",
            json={"meal_date": "2026-12-02", "private-extra-key": "private-extra-value"},
        )

    assert response.status_code == 422
    assert "private-extra" not in response.text
    assert response.json()["error"]["fields"] == [{"loc": ["body"], "type": "extra_forbidden"}]


def test_openapi_exposes_common_validation_error():
    with TestClient(app) as client:
        schema = client.get("/openapi.json").json()

    response = schema["paths"]["/v1/auth/kakao"]["post"]["responses"]["422"]
    assert response["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
    detail = schema["components"]["schemas"]["ErrorResponseDetail"]
    assert "fields" in detail["properties"]
    assert "fields" not in detail["required"]


@pytest.mark.parametrize(("count", "returned"), [(49, 49), (50, 50), (51, 50)])
def test_validation_error_caps_field_details(count, returned):
    unknown_fields = {f"private-extra-{index}": "private-value" for index in range(count)}
    with TestClient(app) as client:
        response = client.post(
            "/v1/households/home-1/dinner-plans",
            json={"meal_date": "2026-12-02", **unknown_fields},
        )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["fields"] == [{"loc": ["body"], "type": "extra_forbidden"}] * returned
    assert "private-extra" not in response.text
    assert "private-value" not in response.text
