from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import household_images
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.db.household_images import ImageUploadReservation

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "image_validation"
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


def test_s3_failure_does_not_publish_image(client, monkeypatch):
    reserve = Mock(return_value=ImageUploadReservation(str(uuid4()), "uploading", "test/image"))
    mark_stored = Mock()
    s3 = Mock()
    s3.put_object.side_effect = OSError("test storage failure")
    monkeypatch.setattr(household_images, "reserve_image_upload", reserve)
    monkeypatch.setattr(household_images, "mark_image_stored", mark_stored)
    monkeypatch.setattr(household_images, "_s3_client", lambda: s3)

    response = upload(
        client,
        f"/v1/households/{uuid4()}/images",
        uuid4(),
        "plate_without_face.jpg",
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "IMAGE_STORE_UNAVAILABLE"
    reserve.assert_called_once()
    s3.put_object.assert_called_once()
    mark_stored.assert_not_called()


@pytest.mark.parametrize("bucket", ["", "   "])
def test_blank_photo_bucket_never_reserves_or_uploads(client, monkeypatch, bucket):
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
