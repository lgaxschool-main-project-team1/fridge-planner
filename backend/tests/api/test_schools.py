from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.tools import neis_schools


def test_search_filters_schools_without_codes(monkeypatch):
    school = {
        "ATPT_OFCDC_SC_CODE": "B10",
        "SD_SCHUL_CODE": "1234567",
        "SCHUL_NM": "예시초등학교",
        "SCHUL_KND_SC_NM": "초등학교",
        "LCTN_SC_NM": "서울특별시",
    }

    def fetch(params, *, endpoint):
        assert endpoint.endswith("/schoolInfo")
        assert params["ATPT_OFCDC_SC_CODE"] == "B10"
        assert params["SCHUL_NM"] == "예시"
        return {
            "schoolInfo": [
                {"head": [{"list_total_count": 2}, {"RESULT": {"CODE": "INFO-000"}}]},
                {"row": [school, {**school, "SD_SCHUL_CODE": ""}]},
            ]
        }

    monkeypatch.setenv("ONEEAT_NEIS_API_KEY", "test-only")
    monkeypatch.setattr(neis_schools, "_get_json", fetch)
    monkeypatch.setitem(
        app.dependency_overrides,
        get_authenticated_user,
        lambda: AuthenticatedUser("actor", frozenset()),
    )
    with TestClient(app) as client:
        response = client.get("/v1/schools", params={"q": "예시", "office_code": "B10"})

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "school_id": "neis:B10:1234567",
                "name": "예시초등학교",
                "office_code": "B10",
                "region": "서울특별시",
            }
        ],
        "next_page": None,
    }


def test_search_requires_server_key(monkeypatch):
    monkeypatch.delenv("ONEEAT_NEIS_API_KEY", raising=False)
    monkeypatch.setitem(
        app.dependency_overrides,
        get_authenticated_user,
        lambda: AuthenticatedUser("actor", frozenset()),
    )
    with TestClient(app) as client:
        response = client.get("/v1/schools", params={"q": "예시"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SCHOOL_DIRECTORY_UNAVAILABLE"
