from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
import pytest
from botocore.exceptions import ClientError, NoCredentialsError
from fastapi.testclient import TestClient
from PIL import Image
from pymysql.err import OperationalError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import images as household_images
from app.api.main import app
from app.db.households.images import ImageUploadReservation

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "image_validation"
SCHEDULE = (
    Path(__file__).resolve().parents[4] / "docs" / "vision" / "t-m02" / "images" / "T-M02.png"
)
BUCKET = "test-photo-bucket"


@pytest.fixture
def client(monkeypatch):
    user = AuthenticatedUser(str(uuid4()), frozenset())
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(household_images, "open_mysql", nullcontext)
    monkeypatch.setattr(household_images, "check_image_upload_permission", Mock())
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", BUCKET)

    with TestClient(app) as test_client:
        yield test_client


def upload(client, path, key, filename):
    return client.post(
        path,
        headers={"Idempotency-Key": str(key)},
        data={"image_type": "plate_after"},
        files={"file": (filename, (FIXTURES / filename).read_bytes(), "image/jpeg")},
    )


def test_face_rejection_never_reserves_or_uploads(client, monkeypatch):
    reserve = Mock()
    s3_client = Mock()
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "_s3_client", s3_client)

    response = upload(
        client,
        f"/v1/households/{uuid4()}/images",
        uuid4(),
        "plate_with_distant_face.jpg",
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "FACE_DETECTED"
    reserve.assert_not_called()
    s3_client.assert_not_called()


@pytest.mark.parametrize(
    ("image_type", "accepted"), [("fridge", True), ("plate_after", False), ("meal_schedule", False)]
)
def test_only_fridge_photos_use_the_fridge_face_threshold(
    client, monkeypatch, image_type, accepted
):
    # Sliced pork scored 0.66 on YuNet: a fridge photo passes, a plate photo stays strict.
    image_id = str(uuid4())
    reserve = Mock(return_value=ImageUploadReservation(image_id, "uploading", "fixture/original"))
    s3 = Mock()
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "mark_image_stored", Mock(return_value=True))
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)

    response = client.post(
        f"/v1/households/{uuid4()}/images",
        headers={"Idempotency-Key": str(uuid4())},
        data={"image_type": image_type},
        files={
            "file": (
                "fridge.jpg",
                (FIXTURES / "fridge_meat_without_face.jpg").read_bytes(),
                "image/jpeg",
            )
        },
    )

    if accepted:
        assert response.status_code == 201
        s3.put_object.assert_called_once()
    else:
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "FACE_DETECTED"
        reserve.assert_not_called()
        s3.put_object.assert_not_called()


@pytest.mark.parametrize("image_type", ["meal_schedule", "fridge", "plate_after"])
def test_bright_original_schedule_uses_document_policy_only(client, monkeypatch, image_type):
    image_id = str(uuid4())
    reserve = Mock(return_value=ImageUploadReservation(image_id, "uploading", "fixture/original"))
    s3 = Mock()
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "mark_image_stored", Mock(return_value=True))
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)

    response = client.post(
        f"/v1/households/{uuid4()}/images",
        headers={"Idempotency-Key": str(uuid4())},
        data={"image_type": image_type},
        files={"file": ("schedule.png", SCHEDULE.read_bytes(), "image/png")},
    )

    if image_type == "meal_schedule":
        assert response.status_code == 201
        assert response.json() == {"image_id": image_id, "status": "stored"}
        assert reserve.call_args.kwargs["image_type"] == "meal_schedule"
        s3.put_object.assert_called_once()
        with Image.open(BytesIO(s3.put_object.call_args.kwargs["Body"])) as stored:
            assert stored.format == "JPEG"
            assert stored.size == (3200, 4528)
            assert not stored.getexif()
            assert stored.convert("L").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)) > 235
    else:
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "IMAGE_LIGHTING"
        reserve.assert_not_called()
        s3.put_object.assert_not_called()


@pytest.mark.parametrize(
    ("status", "code"), [(413, "IMAGE_TOO_LARGE"), (415, "UNSUPPORTED_IMAGE_FORMAT")]
)
def test_invalid_upload_returns_common_error_without_writing(client, monkeypatch, status, code):
    reserve = Mock()
    s3_client = Mock()
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "_s3_client", s3_client)

    if status == 413:
        file = ("oversized.jpg", b"\0" * (10 * 1024 * 1024 + 1), "image/jpeg")
    else:
        with BytesIO() as buffer:
            Image.new("RGB", (16, 16)).save(buffer, format="GIF")
            file = ("unsupported.gif", buffer.getvalue(), "image/gif")

    response = client.post(
        f"/v1/households/{uuid4()}/images",
        headers={"Idempotency-Key": str(uuid4())},
        data={"image_type": "plate_after"},
        files={"file": file},
    )

    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert set(response.json()) == {"error"}
    error = response.json()["error"]
    assert set(error) == {"code", "message", "request_id"}
    assert error["code"] == code
    assert error["message"]
    assert error["request_id"] == response.headers["X-Request-ID"]
    reserve.assert_not_called()
    s3_client.assert_not_called()


def test_completed_upload_replay_does_not_write_to_s3_again(client, monkeypatch):
    image_id = str(uuid4())
    object_key = "test/plate/original"
    reserve = Mock(
        side_effect=[
            ImageUploadReservation(image_id, "uploading", object_key),
            ImageUploadReservation(image_id, "stored"),
        ]
    )
    mark_stored = Mock(return_value=True)
    s3 = Mock()
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "mark_image_stored", mark_stored)
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)

    path = f"/v1/households/{uuid4()}/images"
    key = uuid4()
    first = upload(client, path, key, "plate_without_face.jpg")
    replay = upload(client, path, key, "plate_without_face.jpg")

    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json() == {"image_id": image_id, "status": "stored"}
    assert first.headers["Cache-Control"] == "no-store"
    assert (
        reserve.call_args_list[0].kwargs["request_hash"]
        == (reserve.call_args_list[1].kwargs["request_hash"])
    )
    s3.put_object.assert_called_once()
    stored = s3.put_object.call_args.kwargs
    assert stored["Bucket"] == BUCKET
    assert stored["Key"] == object_key
    assert stored["ContentType"] == "image/jpeg"
    assert stored["Body"].startswith(b"\xff\xd8")
    mark_stored.assert_called_once()


@pytest.mark.parametrize("already_written", [False, True])
def test_failed_upload_retries_with_same_image_and_key(client, monkeypatch, already_written):
    image_id = str(uuid4())
    object_key = "test/image"
    reservation = ImageUploadReservation(image_id, "uploading", object_key)
    reserve = Mock(return_value=reservation)
    mark_stored = Mock(side_effect=[False, True] if already_written else [True])
    mark_failed = Mock()
    s3 = Mock()
    if already_written:
        precondition_failed = ClientError(
            {"ResponseMetadata": {"HTTPStatusCode": 412}}, "PutObject"
        )
        s3.put_object.side_effect = [None, precondition_failed]
    else:
        s3.put_object.side_effect = [OSError("test storage failure"), None]
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "mark_image_stored", mark_stored)
    monkeypatch.setattr(household_images, "mark_image_upload_failed", mark_failed)
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)

    household_id = uuid4()
    path = f"/v1/households/{household_id}/images"
    key = uuid4()
    failed = upload(client, path, key, "plate_without_face.jpg")
    assert failed.status_code == 503
    assert failed.json()["error"]["code"] == "IMAGE_STORE_UNAVAILABLE"
    mark_failed.assert_called_once_with(None, household_id=household_id, image_id=image_id)
    assert mark_stored.call_count == int(already_written)

    retried = upload(client, path, key, "plate_without_face.jpg")
    assert retried.status_code == 201
    assert retried.json() == {"image_id": image_id, "status": "stored"}
    assert reserve.call_args_list[0] == reserve.call_args_list[1]
    assert s3.put_object.call_args_list[0] == s3.put_object.call_args_list[1]
    assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"
    assert mark_stored.call_count == int(already_written) + 1


@pytest.mark.parametrize("bucket", ["", "   "])
def test_blank_photo_bucket_never_reserves_or_uploads(client, monkeypatch, bucket, caplog):
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", bucket)
    reserve = Mock()
    s3_client = Mock()
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "_s3_client", s3_client)

    response = upload(
        client,
        f"/v1/households/{uuid4()}/images",
        uuid4(),
        "plate_without_face.jpg",
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "IMAGE_STORE_UNAVAILABLE"
    reserve.assert_not_called()
    s3_client.assert_not_called()
    assert "stage=bucket_config exception_type=ValueError" in caplog.text


@pytest.mark.parametrize(
    ("step", "error", "stage", "exception_type"),
    [
        ("reserve", OperationalError(1213, "private marker"), "db_reservation", "OperationalError"),
        (
            "put",
            ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "private marker"}}, "PutObject"
            ),
            "s3_put",
            "ClientError",
        ),
        ("put", NoCredentialsError(), "s3_put", "NoCredentialsError"),
        ("publish", OperationalError(2013, "private marker"), "db_publish", "OperationalError"),
    ],
)
def test_upload_store_failure_logs_stage_without_details(
    client, monkeypatch, caplog, step, error, stage, exception_type
):
    image_id = str(uuid4())
    reserve = Mock(return_value=ImageUploadReservation(image_id, "uploading", "fixture/original"))
    mark_stored = Mock(return_value=True)
    s3 = Mock()
    targets = {"reserve": reserve, "put": s3.put_object, "publish": mark_stored}
    targets[step].side_effect = error
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "mark_image_stored", mark_stored)
    monkeypatch.setattr(household_images, "mark_image_upload_failed", Mock())
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)

    response = upload(client, f"/v1/households/{uuid4()}/images", uuid4(), "plate_without_face.jpg")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "IMAGE_STORE_UNAVAILABLE"
    assert f"stage={stage} exception_type={exception_type}" in caplog.text
    assert "private marker" not in caplog.text
    assert "fixture/original" not in caplog.text


def test_in_progress_upload_returns_conflict_without_writing(client, monkeypatch):
    reserve = Mock(return_value=ImageUploadReservation(str(uuid4()), "uploading"))
    s3_client = Mock()
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "_s3_client", s3_client)

    response = upload(
        client,
        f"/v1/households/{uuid4()}/images",
        uuid4(),
        "plate_without_face.jpg",
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IMAGE_UPLOAD_PENDING"
    s3_client.assert_not_called()


def test_get_image_status_returns_only_metadata(client, monkeypatch):
    reader = Mock(return_value=("plate_after", "stored"))
    monkeypatch.setattr(household_images, "read_image_status", reader)
    household_id, image_id = uuid4(), uuid4()

    response = client.get(f"/v1/households/{household_id}/images/{image_id}")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "image_id": str(image_id),
        "image_type": "plate_after",
        "status": "stored",
    }
    assert reader.call_args.kwargs["household_id"] == household_id
    assert reader.call_args.kwargs["image_id"] == image_id


def test_get_image_status_requires_authentication(client, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: None)
    reader = Mock()
    monkeypatch.setattr(household_images, "read_image_status", reader)

    response = client.get(f"/v1/households/{uuid4()}/images/{uuid4()}")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    reader.assert_not_called()


@pytest.mark.parametrize(
    ("result", "status", "code"),
    [(None, 404, "IMAGE_NOT_FOUND"), (OSError(), 503, "IMAGE_STORE_UNAVAILABLE")],
)
def test_get_image_status_errors(client, monkeypatch, result, status, code):
    reader = Mock(return_value=None, side_effect=result)
    monkeypatch.setattr(household_images, "read_image_status", reader)

    response = client.get(f"/v1/households/{uuid4()}/images/{uuid4()}")

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.headers["Cache-Control"] == "no-store"


def test_image_content_redirects_to_short_lived_url(client, monkeypatch):
    reader = Mock(return_value="images/test/finalized")
    s3 = Mock()
    s3.generate_presigned_url.return_value = "https://example.test/image?signature=test"
    monkeypatch.setattr(household_images, "read_image_content_key", reader)
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)
    household_id, image_id = uuid4(), uuid4()

    response = client.get(
        f"/v1/households/{household_id}/images/{image_id}/content", follow_redirects=False
    )

    assert response.status_code == 307
    assert response.headers["Location"] == "https://example.test/image?signature=test"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert reader.call_args.kwargs["household_id"] == household_id
    assert reader.call_args.kwargs["image_id"] == image_id
    s3.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={
            "Bucket": BUCKET,
            "Key": "images/test/finalized",
            "ResponseCacheControl": "private, no-store",
            "ResponseContentType": "image/jpeg",
        },
        ExpiresIn=60,
    )


@pytest.mark.parametrize("status", [401, 404, 503])
def test_image_content_errors_do_not_sign(client, monkeypatch, status):
    if status == 401:
        monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: None)
    reader = Mock(return_value=None, side_effect=OSError() if status == 503 else None)
    signer = Mock()
    monkeypatch.setattr(household_images, "read_image_content_key", reader)
    monkeypatch.setattr(household_images, "_s3_client", signer)

    response = client.get(f"/v1/households/{uuid4()}/images/{uuid4()}/content")

    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert "Location" not in response.headers
    signer.assert_not_called()
    if status == 401:
        reader.assert_not_called()


def test_s3_content_url_uses_regional_host_and_expires_in_one_minute(client, monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-northeast-2")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-access-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret-key")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("AWS_SECURITY_TOKEN", raising=False)
    monkeypatch.setattr(boto3, "DEFAULT_SESSION", None)
    monkeypatch.setattr(
        household_images, "read_image_content_key", Mock(return_value="images/test/original")
    )
    household_images._s3_client.cache_clear()
    try:
        response = client.get(
            f"/v1/households/{uuid4()}/images/{uuid4()}/content", follow_redirects=False
        )
    finally:
        household_images._s3_client.cache_clear()

    assert response.status_code == 307
    location = urlsplit(response.headers["Location"])
    assert location.scheme == "https"
    assert location.hostname == f"{BUCKET}.s3.ap-northeast-2.amazonaws.com"
    assert parse_qs(location.query)["X-Amz-Expires"] == ["60"]


def test_delete_image_can_retry_after_partial_storage_failure(client, monkeypatch):
    keys = ("images/test/original", "images/test/finalized")
    begin = Mock(side_effect=[keys, keys, ()])
    finish = Mock()
    s3 = Mock()
    s3.delete_object.side_effect = [None, OSError("unavailable"), None, None]
    monkeypatch.setattr(household_images, "begin_image_deletion", begin)
    monkeypatch.setattr(household_images, "finish_image_deletion", finish)
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)
    image_id = uuid4()
    path = f"/v1/households/{uuid4()}/images/{image_id}"

    failed = client.delete(path)
    assert failed.status_code == 503
    assert failed.json()["error"]["code"] == "IMAGE_STORE_UNAVAILABLE"
    finish.assert_not_called()

    retried = client.delete(path)
    repeated = client.delete(path)
    assert retried.status_code == repeated.status_code == 200
    assert retried.json() == repeated.json() == {"image_id": str(image_id), "status": "deleted"}
    assert retried.headers["Cache-Control"] == "no-store"
    assert [call.kwargs for call in s3.delete_object.call_args_list] == [
        {"Bucket": BUCKET, "Key": key} for key in keys * 2
    ]
    finish.assert_called_once()


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (None, 401, "UNAUTHENTICATED"),
        (household_images.ImageDeletionForbidden, 403, "FORBIDDEN"),
        (household_images.ImageHouseholdNotFound, 404, "IMAGE_NOT_FOUND"),
        (household_images.ImageDeletionConflict, 409, "IMAGE_PROCESSING"),
    ],
)
def test_delete_image_rejected_requests_do_not_call_s3(client, monkeypatch, error, status, code):
    if error is None:
        monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: None)
    begin = Mock(side_effect=error)
    s3 = Mock()
    monkeypatch.setattr(household_images, "begin_image_deletion", begin)
    monkeypatch.setattr(household_images, "_s3_client", s3)

    response = client.delete(f"/v1/households/{uuid4()}/images/{uuid4()}")

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.headers["Cache-Control"] == "no-store"
    s3.assert_not_called()
    if status == 401:
        begin.assert_not_called()
