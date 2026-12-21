from contextlib import nullcontext
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import favorite_menus
from app.api.main import app
from app.auth.membership_reader import HouseholdMembership
from app.db.households import favorite_menus as store
from app.db.households.favorite_menus import FavoriteMenuVersionConflict
from app.planning.display_fixes import DUPLICATES, HELD, HIDDEN


@pytest.fixture
def favorites_api(monkeypatch):
    hid, uid = str(uuid4()), str(uuid4())
    parent = AuthenticatedUser(uid, frozenset({hid}), (HouseholdMembership(hid, "parent"),))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: parent)
    monkeypatch.setattr(favorite_menus, "open_mysql", nullcontext)
    with TestClient(app) as client:
        yield client, hid, uid


def test_initial_favorites_visible_to_member(favorites_api, monkeypatch):
    client, hid, uid = favorites_api
    member = AuthenticatedUser(uid, frozenset({hid}), (HouseholdMembership(hid, "member"),))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: member)
    read = Mock(return_value=(0, []))
    monkeypatch.setattr(favorite_menus, "read_favorite_menus", read)
    path = f"/v1/households/{hid}/favorite-menus"
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"version": 0, "menu_ids": []}
    assert client.put(path, json={"expected_version": 0, "menu_ids": []}).status_code == 403
    assert client.get(f"/v1/households/{uuid4()}/favorite-menus").status_code == 404
    read.assert_called_once_with(None, hid)


def test_saved_names_only_describe_this_households_saved_ids(favorites_api, monkeypatch):
    client, hid, _ = favorites_api
    monkeypatch.setattr(favorite_menus, "read_favorite_menus", lambda *_: (4, ["old", "gone"]))
    monkeypatch.setattr(
        favorite_menus, "_catalog_names", lambda: {"old": "새우볶음", "other": "두부조림"}
    )
    path = f"/v1/households/{hid}/favorite-menus"
    assert client.get(path).json() == {"version": 4, "menu_ids": ["old", "gone"]}
    response = client.get(path, params={"include_names": True})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "version": 4,
        "menu_ids": ["old", "gone"],
        "menu_names": {"old": "새우볶음"},
    }
    assert (
        client.get(
            f"/v1/households/{uuid4()}/favorite-menus", params={"include_names": True}
        ).status_code
        == 404
    )


def test_unavailable_error_identifies_only_rejected_input_positions(favorites_api, monkeypatch):
    client, hid, _ = favorites_api
    monkeypatch.setattr(favorite_menus, "_reviewed_menu_ids", lambda: frozenset({"ok"}))
    save = Mock()
    monkeypatch.setattr(favorite_menus, "replace_favorite_menus", save)
    response = client.put(
        f"/v1/households/{hid}/favorite-menus",
        json={"expected_version": 0, "menu_ids": ["ok", "gone", "held"]},
    )
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["fields"] == [
        {"loc": ["body", "menu_ids", 1], "type": "favorite_menu_unavailable"},
        {"loc": ["body", "menu_ids", 2], "type": "favorite_menu_unavailable"},
    ]
    save.assert_not_called()


def test_favorite_write_validates_catalog_and_input(favorites_api, monkeypatch):
    client, hid, uid = favorites_api
    save = Mock(return_value=(1, ["F3065"]))
    monkeypatch.setattr(favorite_menus, "replace_favorite_menus", save)
    path = f"/v1/households/{hid}/favorite-menus"
    assert client.put(path, json={"expected_version": 0, "menu_ids": ["F3065"]}).json() == {
        "version": 1,
        "menu_ids": ["F3065"],
    }
    save.assert_called_once_with(
        None,
        household_id=hid,
        user_id=uid,
        expected_version=0,
        menu_ids=["F3065"],
        hidden_ids=HIDDEN,
    )
    removed = client.put(path, json={"expected_version": 1, "menu_ids": ["C001"]})
    assert removed.status_code == 422
    assert removed.json()["error"]["code"] == "FAVORITE_MENU_UNAVAILABLE"
    assert (
        client.put(path, json={"expected_version": 1, "menu_ids": ["F3065", "F3065"]}).status_code
        == 422
    )
    assert (
        client.put(
            path, json={"expected_version": 1, "menu_ids": [f"F{i}" for i in range(21)]}
        ).status_code
        == 422
    )
    assert save.call_count == 1
    save.side_effect = FavoriteMenuVersionConflict
    stale = client.put(path, json={"expected_version": 0, "menu_ids": []})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"


@pytest.mark.parametrize("hidden", [next(iter(HELD)), next(iter(DUPLICATES))])
def test_a_hidden_menu_stays_a_favorite_but_is_not_added(favorites_api, monkeypatch, hidden):
    """Taking a menu off the list must not lock the favorites that already hold it (#485)."""
    client, hid, _ = favorites_api
    connection = MagicMock()
    connection.cursor.return_value.fetchone.return_value = ("parent",)
    monkeypatch.setattr(favorite_menus, "open_mysql", lambda: nullcontext(connection))
    saved = []
    monkeypatch.setattr(store, "read_favorite_menus", lambda *_: (1, list(saved)))

    def put(menu_ids):
        return client.put(
            f"/v1/households/{hid}/favorite-menus",
            json={"expected_version": 1, "menu_ids": menu_ids},
        )

    added = put(["F3065", hidden])
    assert added.status_code == 422
    assert added.json()["error"]["code"] == "FAVORITE_MENU_UNAVAILABLE"
    assert added.json()["error"]["fields"] == [
        {"loc": ["body", "menu_ids", 1], "type": "favorite_menu_unavailable"}
    ]
    connection.commit.assert_not_called()

    saved = [hidden]
    for menu_ids in ([hidden, "F3065"], ["F3065"], []):
        assert put(menu_ids).json() == {"version": 2, "menu_ids": menu_ids}
