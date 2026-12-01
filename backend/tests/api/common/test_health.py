from fastapi.testclient import TestClient

from app.api.main import app


def test_health_is_available_without_external_services():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
