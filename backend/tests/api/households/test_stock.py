from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymysql.err import OperationalError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import stock
from app.api.main import app
from app.auth.membership_reader import HouseholdMembership
from app.db.households import stock as stock_store
from app.db.households.stock import StockEntry, StockVersionConflict, write_stock
from app.planning.quantities import exact_recipe_stock_amounts

HOUSEHOLD, ACTOR = str(uuid4()), str(uuid4())
PATH = f"/v1/households/{HOUSEHOLD}/stock"


@pytest.fixture
def api(monkeypatch):
    user = AuthenticatedUser(
        ACTOR, frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "parent"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(stock, "_ingredient_names", lambda: {"egg": "달걀", "onion": "양파"})
    monkeypatch.setattr(stock, "open_mysql", lambda: nullcontext(Mock()))
    read = Mock(return_value=[])
    write = Mock(return_value=StockEntry("egg", False, datetime.now(UTC), 1))
    monkeypatch.setattr(stock, "read_stock", read)
    monkeypatch.setattr(stock, "write_stock", write)
    with TestClient(app) as client:
        yield client, read, write


def test_stock_keeps_absence_separate_from_missing_and_old_entries(api):
    client, read, _ = api
    assert client.get(PATH).json() == {"stock_status": "empty", "items": []}
    now = datetime.now(UTC)
    read.return_value = [
        StockEntry("egg", False, now, 1),
        StockEntry("onion", True, now - timedelta(hours=25), 2),
    ]

    response = client.get(PATH)

    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["stock_status"] == "ok"
    egg, onion = response.json()["items"]
    assert (egg["present"], egg["state"], egg["origin"]) == (False, "recent", "parent")
    assert (onion["present"], onion["state"]) == (True, "stale")
    read.side_effect = OperationalError(2003, "unavailable")
    response = client.get(PATH)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "STOCK_STORE_UNAVAILABLE"


def test_no_expiry_switch_keeps_old_parent_rows_current(api, monkeypatch):
    """#125 (가): with ONEEAT_STOCK_NO_EXPIRY=on an old confirmation is still current;
    recipe-use estimates stay ``estimated``."""
    client, read, _ = api
    now = datetime.now(UTC)
    old = StockEntry("onion", True, now - timedelta(days=9), 2)
    estimated = StockEntry(
        "egg",
        True,
        now - timedelta(days=2),
        3,
        quantity_estimated=True,
        quantity_estimated_at=now - timedelta(days=1),
    )
    read.return_value = [estimated, old]
    monkeypatch.setenv("ONEEAT_STOCK_NO_EXPIRY", "on")
    states = {item["ingredient_id"]: item["state"] for item in client.get(PATH).json()["items"]}
    assert states == {"onion": "recent", "egg": "estimated"}
    monkeypatch.setenv("ONEEAT_STOCK_NO_EXPIRY", "off")
    assert old.state_at(now) == "stale"


def test_parent_search_and_versioned_save(api):
    client, _, write = api
    assert client.get(f"{PATH}/ingredients", params={"q": " 달 걀 "}).json() == [
        {"ingredient_id": "egg", "name": "달걀"}
    ]
    assert client.get(f"{PATH}/ingredients", params={"q": "계란"}).json() == [
        {"ingredient_id": "egg", "name": "달걀"}
    ]
    body = {"present": False, "expected_version": 0}
    response = client.put(f"{PATH}/egg", json=body)
    assert response.status_code == 200
    assert response.json()["version"] == 1
    assert write.call_args.kwargs == {
        "household_id": HOUSEHOLD,
        "user_id": ACTOR,
        "ingredient_id": "egg",
        **body,
    }
    assert client.put(f"{PATH}/unknown", json=body).status_code == 404
    write.side_effect = StockVersionConflict
    response = client.put(f"{PATH}/egg", json=body)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "VERSION_CONFLICT"


def test_stock_search_places_exact_names_before_limited_substring_matches(api, monkeypatch):
    client, _, _ = api
    monkeypatch.setattr(stock, "_ingredient_names", lambda: {"leek": "대파", "onion": "파"})
    assert client.get(f"{PATH}/ingredients", params={"q": "파", "limit": 1}).json() == [
        {"ingredient_id": "onion", "name": "파"}
    ]


@pytest.mark.parametrize(
    ("households", "status"),
    [((), 404), ((HouseholdMembership(HOUSEHOLD, "member"),), 403)],
)
def test_unprivileged_users_cannot_read_or_write_stock(api, monkeypatch, households, status):
    client, read, write = api
    user = AuthenticatedUser(ACTOR, frozenset(h.household_id for h in households), households)
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)

    assert client.get(PATH).status_code == status
    assert (
        client.put(f"{PATH}/egg", json={"present": True, "expected_version": 0}).status_code
        == status
    )
    read.assert_not_called()
    write.assert_not_called()


def test_stock_store_does_not_write_after_concurrent_change():
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.side_effect = [("parent",), (HOUSEHOLD,), (2,)]

    with pytest.raises(StockVersionConflict):
        write_stock(
            connection,
            household_id=HOUSEHOLD,
            user_id=ACTOR,
            ingredient_id="egg",
            present=True,
            expected_version=1,
        )

    assert cursor.execute.call_count == 3
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


def test_stock_accepts_whole_egg_counts_and_keeps_estimates_out_of_recent_stock(api):
    client, _, write = api
    now = datetime.now(UTC)
    write.return_value = StockEntry(
        "egg",
        True,
        now,
        2,
        quantity=Decimal("6"),
        quantity_unit="개",
        quantity_checked_at=now,
        quantity_estimated=True,
    )
    body = {"present": True, "expected_version": 1, "quantity": {"value": 8, "unit": "개"}}
    response = client.put(f"{PATH}/egg", json=body)
    assert response.status_code == 200
    assert response.json()["quantity"] == 6
    assert response.json()["state"] == "estimated"
    assert response.json()["quantity_estimated"] is True
    assert write.call_args.kwargs["amount"] == (Decimal("8"), "개")
    body["quantity"]["value"] = 1.5
    assert client.put(f"{PATH}/egg", json=body).status_code == 422
    body["present"] = False
    body["quantity"]["value"] = 8
    assert client.put(f"{PATH}/egg", json=body).status_code == 422


def test_recipe_use_uses_saved_plan_and_no_client_amount(api, monkeypatch):
    client, _, _ = api
    plan_id = str(uuid4())
    apply = Mock(
        return_value={
            "plan_id": plan_id,
            "deductions": [{"ingredient_id": "egg", "unit": "개", "used": 2, "remaining": 6}],
        }
    )
    monkeypatch.setattr(stock, "apply_recipe_stock_use", apply)
    assert client.put(f"{PATH}/recipe-use/{plan_id}", json={"confirmed": False}).status_code == 422
    assert (
        client.put(
            f"{PATH}/recipe-use/{plan_id}", json={"confirmed": True, "used": 100}
        ).status_code
        == 422
    )
    apply.assert_not_called()
    response = client.put(f"{PATH}/recipe-use/{plan_id}", json={"confirmed": True})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == apply.return_value
    assert apply.call_args.kwargs | {"today": None} == {
        "household_id": HOUSEHOLD,
        "user_id": ACTOR,
        "plan_id": plan_id,
        "today": None,
    }


def test_confirmed_recipe_use_skips_other_units_and_applies_once(monkeypatch):
    """A rounded egg count never touches gram stock, and a saved receipt is only replayed."""
    now = datetime.now(UTC)
    plan = {
        "status": "approved",
        "meal_date": now.astimezone(stock_store._SEOUL).date(),
        "approved_at": now,
        "ingredients": [
            {"ingredient_id": i, "unit": unit, "need_min": n, "need_max": n, "to_buy": buy}
            for i, unit, n, buy in (
                ("egg", "개", 2, False),
                ("shrimp", "마리", 8, False),
                ("bought", "개", 1, True),
            )
        ],
    }

    def entry(id_, value, unit):
        return StockEntry(
            id_, True, now, 1, quantity=Decimal(value), quantity_unit=unit, quantity_checked_at=now
        )

    entries = [entry("egg", 300, "g"), entry("shrimp", 10, "개"), entry("bought", 5, "개")]
    saved = Mock(return_value=None)
    monkeypatch.setattr(stock_store, "lock_parent_household", Mock())
    monkeypatch.setattr(stock_store, "read_dinner_plan", Mock(return_value=plan))
    monkeypatch.setattr(stock_store, "read_stock", Mock(return_value=entries))
    monkeypatch.setattr(stock_store, "read_recipe_stock_use", saved)
    args = dict(household_id=HOUSEHOLD, user_id=ACTOR, plan_id="p", today=plan["meal_date"])

    connection = Mock()
    receipt = stock_store.apply_recipe_stock_use(connection, **args)
    assert receipt["deductions"] == [
        {"ingredient_id": "shrimp", "unit": "개", "used": 8.0, "remaining": 2.0}
    ]
    assert connection.cursor.return_value.execute.call_count == 2  # one stock row, one receipt

    saved.return_value = receipt
    again = Mock()
    assert stock_store.apply_recipe_stock_use(again, **args) == receipt
    again.cursor.return_value.execute.assert_not_called()


def test_only_exact_grams_and_whole_counts_are_eligible_for_deduction():
    def row(id_, unit, low, high):
        return {"ingredient_id": id_, "unit": unit, "need_min": low, "need_max": high}

    assert exact_recipe_stock_amounts(
        [
            row("tofu", "g", 150, 150),
            row("egg", "개", 2, 2),
            {**row("bought", "개", 2, 2), "to_buy": True},
            row("scallion", "g", 20, 25),
            row("oil", "ml", 10, 10),
            row("half", "개", 0.5, 0.5),
            row("duplicate", "g", 2, 2),
            row("duplicate", "개", 1, 1),
        ]
    ) == {"tofu": (Decimal("150"), "g"), "egg": (Decimal("2"), "개")}


@pytest.mark.parametrize("present", [False, True])
def test_absent_stock_clears_its_package_dates(present):
    connection = Mock()
    cursor = connection.cursor.return_value
    row = ("egg", present, datetime.now(UTC).replace(tzinfo=None), 2, None, None, None, False, None)
    cursor.fetchone.side_effect = [("parent",), (HOUSEHOLD,), (1,), row]

    write_stock(
        connection,
        household_id=HOUSEHOLD,
        user_id=ACTOR,
        ingredient_id="egg",
        present=present,
        expected_version=1,
    )

    sql = [call.args[0] for call in cursor.execute.call_args_list]
    ended = [text for text in sql if text.startswith("UPDATE household_stock_package")]
    assert len(ended) == (0 if present else 1)
    assert all("ended_at IS NULL" in text and "label_kind = NULL" in text for text in ended)
    connection.commit.assert_called_once()


SCAN_KEY = str(uuid4())


@pytest.fixture
def scan_api(api, monkeypatch):
    client, _, _ = api
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setenv("ONEEAT_STOCK_SCAN", "on")
    fridge_key = Mock(return_value="images/home/fridge/original")
    create = Mock(return_value=(str(uuid4()), True))
    publish = Mock()
    monkeypatch.setattr(stock, "read_stored_fridge_key", fridge_key)
    monkeypatch.setattr(stock, "create_job_once", create)
    monkeypatch.setattr(stock, "publish_job", publish)
    return client, fridge_key, create, publish


def test_stock_scan_starts_one_parent_job_for_a_stored_fridge_photo(scan_api):
    client, fridge_key, create, publish = scan_api
    image_id = str(uuid4())

    response = client.post(
        f"{PATH}/scans", json={"image_id": image_id}, headers={"Idempotency-Key": SCAN_KEY}
    )

    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert response.headers["Cache-Control"] == "no-store"
    assert str(fridge_key.call_args.kwargs["image_id"]) == image_id
    kwargs = create.call_args.kwargs
    assert (kwargs["graph"], kwargs["request_payload"]) == ("stock_scan", {"image_id": image_id})
    assert (kwargs["created_by"], str(kwargs["idempotency_key"])) == (ACTOR, SCAN_KEY)
    publish.assert_called_once()

    # A replay returns the same job without publishing again.
    create.return_value = (create.return_value[0], False)
    client.post(f"{PATH}/scans", json={"image_id": image_id}, headers={"Idempotency-Key": SCAN_KEY})
    publish.assert_called_once()


def test_stock_scan_rejects_missing_photo_bad_key_and_closed_store(scan_api, monkeypatch):
    client, fridge_key, create, _ = scan_api
    body = {"image_id": str(uuid4())}
    response = client.post(f"{PATH}/scans", json=body, headers={"Idempotency-Key": "nope"})
    assert response.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"

    fridge_key.return_value = None
    response = client.post(f"{PATH}/scans", json=body, headers={"Idempotency-Key": SCAN_KEY})
    assert (response.status_code, response.json()["error"]["code"]) == (404, "IMAGE_NOT_FOUND")
    create.assert_not_called()

    monkeypatch.setenv("ONEEAT_JOB_READER", "memory")
    response = client.post(f"{PATH}/scans", json=body, headers={"Idempotency-Key": SCAN_KEY})
    assert response.status_code == 503


def test_members_cannot_start_a_stock_scan(scan_api, monkeypatch):
    client, _, create, _ = scan_api
    member = AuthenticatedUser(
        ACTOR, frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "member"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: member)
    response = client.post(
        f"{PATH}/scans", json={"image_id": str(uuid4())}, headers={"Idempotency-Key": SCAN_KEY}
    )
    assert response.status_code == 403
    create.assert_not_called()


def test_stock_scan_is_off_unless_switched_on(scan_api, monkeypatch):
    client, fridge_key, create, _ = scan_api
    body = {"image_id": str(uuid4())}
    for value in (None, "off", ""):
        if value is None:
            monkeypatch.delenv("ONEEAT_STOCK_SCAN", raising=False)
        else:
            monkeypatch.setenv("ONEEAT_STOCK_SCAN", value)
        response = client.post(f"{PATH}/scans", json=body, headers={"Idempotency-Key": SCAN_KEY})
        assert (response.status_code, response.json()["error"]["code"]) == (404, "NOT_FOUND")
    fridge_key.assert_not_called()
    create.assert_not_called()


def _run_prepare(create, connection):
    """Call the prepare hook the route handed to create_job_once, as a new job would."""
    return create.call_args.kwargs["prepare_new_job"](connection)


def test_stock_scan_requires_service_consent_for_a_new_job(scan_api, monkeypatch):
    client, _, create, publish = scan_api
    image_id = str(uuid4())
    consent = Mock()
    monkeypatch.setattr(stock, "require_service_consent", consent)

    def create_like_the_ledger(connection, **kwargs):
        kwargs["prepare_new_job"](connection)
        return str(uuid4()), True

    create.side_effect = create_like_the_ledger
    response = client.post(
        f"{PATH}/scans", json={"image_id": image_id}, headers={"Idempotency-Key": SCAN_KEY}
    )
    assert response.status_code == 202
    assert consent.call_args.args[1] == HOUSEHOLD
    assert consent.call_args.kwargs == {"lock": True}
    assert _run_prepare(create, Mock()) == {"image_id": image_id}

    consent.side_effect = stock.ServiceConsentRequired
    publish.reset_mock()
    response = client.post(
        f"{PATH}/scans", json={"image_id": image_id}, headers={"Idempotency-Key": str(uuid4())}
    )
    assert (response.status_code, response.json()["error"]["code"]) == (
        403,
        "SERVICE_CONSENT_REQUIRED",
    )
    assert response.headers["Cache-Control"] == "no-store"
    publish.assert_not_called()


# --- #125 (가) fridge video import -------------------------------------------------

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


@pytest.fixture
def video_api(api, monkeypatch):
    client, _, _ = api
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setenv("ONEEAT_STOCK_VIDEO", "on")
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "private-bucket")
    s3 = Mock()

    def prepare_and_create(connection, **kwargs):
        kwargs["prepare_new_job"](connection)
        return str(uuid4()), True

    create = Mock(side_effect=prepare_and_create)
    publish = Mock()
    consent = Mock()
    monkeypatch.setattr(stock, "photo_s3_client", lambda: s3)
    monkeypatch.setattr(stock, "create_job_once", create)
    monkeypatch.setattr(stock, "publish_job", publish)
    monkeypatch.setattr(stock, "require_service_consent", consent)
    return client, s3, create, publish, consent


def test_video_upload_stores_one_private_object_per_request_key(video_api):
    client, s3, _, _, _ = video_api
    key = str(uuid4())
    files = {"file": ("clip.mp4", MP4, "video/mp4")}
    first = client.post(
        f"{PATH}/videos",
        files=files,
        data={"video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": key},
    )
    again = client.post(
        f"{PATH}/videos",
        files=files,
        data={"video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": key},
    )

    assert first.status_code == 201
    assert first.json()["video_id"] == again.json()["video_id"]
    assert first.headers["Cache-Control"] == "no-store"
    put = s3.put_object.call_args.kwargs
    assert put["Bucket"] == "private-bucket"
    assert put["Key"] == f"stock-videos/{HOUSEHOLD}/{first.json()['video_id']}.mp4"
    assert put["CacheControl"] == "private, no-store"


def test_video_upload_rejects_non_video_bad_key_and_off_switch(video_api, monkeypatch):
    client, s3, _, _, _ = video_api
    files = {"file": ("a.jpg", b"\xff\xd8\xff" + b"\x00" * 40, "image/jpeg")}
    response = client.post(
        f"{PATH}/videos",
        files=files,
        data={"video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert (response.status_code, response.json()["error"]["code"]) == (415, "UNSUPPORTED_VIDEO")
    files = {"file": ("clip.mp4", MP4, "video/mp4")}
    response = client.post(
        f"{PATH}/videos",
        files=files,
        data={"video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": "nope"},
    )
    assert response.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"
    monkeypatch.setenv("ONEEAT_STOCK_VIDEO", "off")
    response = client.post(
        f"{PATH}/videos",
        files=files,
        data={"video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert (response.status_code, response.json()["error"]["code"]) == (404, "NOT_FOUND")
    s3.put_object.assert_not_called()


def test_video_scan_starts_one_job_for_stored_videos_in_order(video_api):
    client, s3, create, publish, _ = video_api
    ids = [str(uuid4()), str(uuid4())]
    key = str(uuid4())
    response = client.post(
        f"{PATH}/video-scans",
        json={"video_ids": ids, "video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 202
    assert [call.kwargs["Key"] for call in s3.head_object.call_args_list] == [
        f"stock-videos/{HOUSEHOLD}/{video_id}.mp4" for video_id in ids
    ]
    kwargs = create.call_args.kwargs
    assert (kwargs["graph"], kwargs["request_payload"]) == (
        "stock_video",
        {"video_ids": ids, "video_consent_version": stock.VIDEO_CONSENT_VERSION},
    )
    publish.assert_called_once()


def test_video_scan_rejects_missing_duplicate_and_too_many_videos(video_api):
    from botocore.exceptions import ClientError

    client, s3, create, _, _ = video_api
    one = str(uuid4())
    for body in (
        {"video_ids": [one, one]},
        {"video_ids": [str(uuid4()) for _ in range(6)]},
        {"video_ids": []},
    ):
        response = client.post(
            f"{PATH}/video-scans", json=body, headers={"Idempotency-Key": str(uuid4())}
        )
        assert response.status_code == 422
    s3.head_object.side_effect = ClientError(
        {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject"
    )
    response = client.post(
        f"{PATH}/video-scans",
        json={"video_ids": [one], "video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert (response.status_code, response.json()["error"]["code"]) == (404, "VIDEO_NOT_FOUND")
    create.assert_called_once()


def test_video_scan_replays_after_worker_deletes_original(video_api):
    from botocore.exceptions import ClientError

    client, s3, create, publish, _ = video_api
    payload = {"video_ids": [str(uuid4())], "video_consent_version": stock.VIDEO_CONSENT_VERSION}
    headers = {"Idempotency-Key": str(uuid4())}
    first = client.post(f"{PATH}/video-scans", json=payload, headers=headers)
    assert first.status_code == 202

    create.side_effect = None
    create.return_value = (first.json()["job_id"], False)
    s3.head_object.reset_mock()
    s3.head_object.side_effect = ClientError(
        {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject"
    )
    replay = client.post(f"{PATH}/video-scans", json=payload, headers=headers)

    assert replay.status_code == 202
    assert replay.json() == first.json()
    s3.head_object.assert_not_called()
    publish.assert_called_once()


def test_members_cannot_upload_or_scan_videos(video_api, monkeypatch):
    client, s3, create, _, _ = video_api
    member = AuthenticatedUser(
        ACTOR, frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "member"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: member)
    files = {"file": ("clip.mp4", MP4, "video/mp4")}
    response = client.post(
        f"{PATH}/videos",
        files=files,
        data={"video_consent_version": stock.VIDEO_CONSENT_VERSION},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 403
    response = client.post(
        f"{PATH}/video-scans",
        json={"video_ids": [str(uuid4())]},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 403
    s3.put_object.assert_not_called()
    create.assert_not_called()


def test_video_requires_separate_current_consent_before_upload_or_scan(video_api):
    client, s3, create, publish, _ = video_api
    headers = {"Idempotency-Key": str(uuid4())}
    upload = client.post(
        f"{PATH}/videos", files={"file": ("clip.mp4", MP4, "video/mp4")}, headers=headers
    )
    scan = client.post(
        f"{PATH}/video-scans",
        json={"video_ids": [str(uuid4())], "video_consent_version": "obsolete"},
        headers=headers,
    )
    for response in (upload, scan):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "VIDEO_CONSENT_REQUIRED"
    s3.put_object.assert_not_called()
    s3.head_object.assert_not_called()
    create.assert_not_called()
    publish.assert_not_called()
