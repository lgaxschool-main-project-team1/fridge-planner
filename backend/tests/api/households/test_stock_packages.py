from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import stock_packages
from app.api.main import app
from app.auth.membership_reader import HouseholdMembership
from app.tools.food_product_lookup import FoodProductLookupUnavailable

HOUSE, ACTOR, PACKAGE = str(uuid4()), str(uuid4()), str(uuid4())
BASE = f"/v1/households/{HOUSE}/stock"
SAVE = f"{BASE}/egg/packages/{PACKAGE}"


def _auth(monkeypatch, role):
    homes = frozenset({HOUSE}) if role else frozenset()
    memberships = (HouseholdMembership(HOUSE, role),) if role else ()
    user = AuthenticatedUser(ACTOR, homes, memberships)
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)


@pytest.mark.parametrize("role, status", [("member", 403), (None, 404)])
def test_outside_or_non_parent_never_reaches_storage_or_lookup(monkeypatch, role, status):
    _auth(monkeypatch, role)
    store = Mock()
    lookup = Mock()
    monkeypatch.setattr(stock_packages, "open_mysql", store)
    monkeypatch.setattr(stock_packages, "lookup_food_product", lookup)

    with TestClient(app) as client:
        assert client.get(f"{BASE}/egg/packages").status_code == status
        assert client.put(SAVE, json={"expected_version": 0, "label": None}).status_code == status
        assert client.get(f"{BASE}/product-lookup?barcode=00880179100005").status_code == status

    store.assert_not_called()
    lookup.assert_not_called()


@pytest.mark.parametrize(
    "label",
    [
        {"kind": "made_on", "date": "2026-12-30"},
        {"kind": "use_by", "date": "2026-02-29"},
        {"kind": "use_by", "date": "20261230"},
        {"kind": "use_by", "date": 1798588800},
        {"kind": "use_by", "date": "0999-12-30"},
        {"kind": "use_by", "date": "2026-12-30", "reference_period_text": "2년"},
    ],
)
def test_invalid_or_unsupported_date_cannot_reach_storage(monkeypatch, label):
    _auth(monkeypatch, "parent")
    store = Mock()
    monkeypatch.setattr(stock_packages, "open_mysql", store)
    with TestClient(app) as client:
        assert client.put(SAVE, json={"expected_version": 0, "label": label}).status_code == 422
    store.assert_not_called()


def test_lookup_failure_allows_unidentified_manual_save(monkeypatch):
    _auth(monkeypatch, "parent")
    lookup = Mock(side_effect=FoodProductLookupUnavailable)
    monkeypatch.setattr(stock_packages, "lookup_food_product", lookup)
    monkeypatch.setattr(stock_packages, "open_mysql", lambda: nullcontext(object()))
    write = Mock(
        return_value={
            "package_id": PACKAGE,
            "label": {"kind": "sell_by", "date": "2026-11-30"},
            "barcode": None,
            "report_number": None,
            "version": 1,
            "updated_at": "2026-12-10T03:00:00Z",
        }
    )
    monkeypatch.setattr(stock_packages, "write_stock_package", write)
    with TestClient(app) as client:
        url = f"{BASE}/product-lookup"
        assert client.get(url).status_code == 422
        assert (
            client.get(
                url, params={"barcode": "00880179100005", "report_number": "195505090011"}
            ).status_code
            == 422
        )
        response = client.get(url, params={"barcode": "00880179100005"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "PRODUCT_LOOKUP_UNAVAILABLE"
        saved = client.put(SAVE, json={"expected_version": 0, "label": write.return_value["label"]})
        assert saved.status_code == 200
        assert saved.headers["Cache-Control"] == "no-store"
        assert saved.json()["label"] == write.return_value["label"]
    lookup.assert_called_once_with("barcode", "00880179100005")
    assert write.call_args.kwargs["label_date"].isoformat() == "2026-11-30"
