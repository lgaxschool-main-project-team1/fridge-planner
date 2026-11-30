from contextlib import nullcontext
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import household_profiles as profiles
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app


@pytest.fixture
def client(monkeypatch):
    user = AuthenticatedUser(str(uuid4()), frozenset())
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(profiles, "open_mysql", nullcontext)
    with TestClient(app) as client:
        yield client


def test_unregistered_allergy_is_unknown(client, monkeypatch):
    child_id = str(uuid4())
    child = {
        "member_id": child_id,
        "kind": "child",
        "nickname": "별명",
        "age": 6,
        "affiliation": "kindergarten",
    }
    monkeypatch.setattr(
        profiles,
        "read_household_profile",
        lambda *args, **kwargs: (1, {"members": [child], "adult_goal": None}, []),
    )
    response = client.get(f"/v1/households/{uuid4()}/profile")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert (body["adult_count"], body["child_count"]) == (0, 1)
    assert body["allergies"] == [{"member_id": child_id, "status": "unknown", "ingredients": []}]


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"allergies": None},
        {"allergies": [{"member_id": str(uuid4()), "status": "unknown", "ingredients": ["대두"]}]},
        {
            "members": [
                {
                    "member_id": str(uuid4()),
                    "kind": "child",
                    "nickname": "별명",
                    "age": 6,
                    "affiliation": "kindergarten",
                    "real_name": "test-private-name",
                }
            ]
        },
    ],
)
def test_patch_rejects_invalid_or_extra_fields(client, changes):
    response = client.patch(
        f"/v1/households/{uuid4()}/profile", json={"expected_version": 0, **changes}
    )
    assert response.status_code == 422
    assert "test-private-name" not in response.text


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (profiles.ProfileForbidden, 403, "FORBIDDEN"),
        (profiles.AllergyConsentRequired, 403, "ALLERGY_CONSENT_REQUIRED"),
        (profiles.ProfileNotFound, 404, "HOUSEHOLD_NOT_FOUND"),
        (profiles.ProfileVersionConflict, 409, "VERSION_CONFLICT"),
        (profiles.ProfileMemberMismatch, 422, "PROFILE_MEMBER_NOT_FOUND"),
    ],
)
def test_patch_maps_authorization_and_validation_errors(client, monkeypatch, failure, status, code):
    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(profiles, "update_household_profile", fail)
    response = client.patch(
        f"/v1/households/{uuid4()}/profile",
        json={"expected_version": 0, "allergies": []},
    )
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == code
