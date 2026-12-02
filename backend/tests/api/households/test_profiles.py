from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import profiles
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


def test_patch_returns_updated_counts_and_fills_missing_allergy_status(client, monkeypatch):
    adult_id, child_id = str(uuid4()), str(uuid4())
    members = [
        {"member_id": adult_id, "kind": "adult", "nickname": "부모"},
        {
            "member_id": child_id,
            "kind": "child",
            "nickname": "아이",
            "age": 6,
            "affiliation": "none",
        },
    ]
    allergies = [{"member_id": child_id, "status": "present", "ingredients": ["양파"]}]
    store = Mock(return_value=(2, {"members": members, "adult_goal": None}, allergies))
    monkeypatch.setattr(profiles, "update_household_profile", store)

    response = client.patch(
        f"/v1/households/{uuid4()}/profile",
        json={"expected_version": 1, "members": members, "allergies": allergies},
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert (body["version"], body["adult_count"], body["child_count"]) == (2, 1, 1)
    assert body["allergies"] == [
        {"member_id": adult_id, "status": "unknown", "ingredients": []},
        *allergies,
    ]
    assert store.call_args.kwargs["expected_version"] == 1
    assert store.call_args.kwargs["changes"]["allergies"] == allergies


def test_unsupported_ingredients_return_only_their_locations(client, monkeypatch):
    def reject(*args, **kwargs):
        raise profiles.UnknownProfileIngredient([(0, 1), (1, 0)])

    monkeypatch.setattr(profiles, "update_household_profile", reject)
    first, second = str(uuid4()), str(uuid4())
    response = client.patch(
        f"/v1/households/{uuid4()}/profile",
        json={
            "expected_version": 0,
            "allergies": [
                {"member_id": first, "status": "present", "ingredients": ["대두", "private-food"]},
                {"member_id": second, "status": "present", "ingredients": ["private-food"]},
            ],
        },
    )

    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    error = response.json()["error"]
    assert error["code"] == "UNKNOWN_ALLERGY_INGREDIENT"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert error["fields"] == [
        {"loc": ["body", "allergies", 0, "ingredients", 1], "type": "unknown_allergy_ingredient"},
        {"loc": ["body", "allergies", 1, "ingredients", 0], "type": "unknown_allergy_ingredient"},
    ]
    assert all(value not in response.text for value in (first, second, "private-food"))
