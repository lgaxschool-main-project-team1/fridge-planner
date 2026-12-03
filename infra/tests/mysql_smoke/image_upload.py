"""Verify image upload idempotency against the disposable CI MySQL database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from threading import Barrier
from unittest.mock import Mock
from uuid import UUID, uuid4

from app.db.connection import open_mysql
from app.db.households.images import (
    ImageDeletionConflict,
    ImageDeletionForbidden,
    ImageHouseholdNotFound,
    ImageUploadKeyConflict,
    begin_image_deletion,
    finish_image_deletion,
    mark_image_stored,
    mark_image_upload_failed,
    read_image_content_key,
    read_image_status,
    read_stored_fridge_key,
    reserve_image_upload,
)
from app.tools.images.plate import CalendarCrop, finalize_plate_image
from app.tools.images.schedule import delete_schedule_image
from PIL import Image


def main() -> None:
    household_id = uuid4()
    user_id = str(uuid4())
    request_key = uuid4()
    request_hash = sha256(b"same photo bytes").digest()
    request_count = 5
    ready = Barrier(request_count)

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))
        cursor.execute(
            "INSERT INTO household (id, display_name) VALUES (%s, %s)",
            (str(household_id), "CI 사진 업로드 가구"),
        )
        cursor.execute(
            "INSERT INTO household_membership (household_id, user_id, role) "
            "VALUES (%s, %s, 'parent')",
            (str(household_id), user_id),
        )

    def reserve(source_hash: bytes, *, synchronize: bool = False):
        with open_mysql() as connection:
            if synchronize:
                ready.wait(timeout=15)
            return reserve_image_upload(
                connection,
                household_id=household_id,
                user_id=user_id,
                image_type="fridge",
                request_key=request_key,
                request_hash=source_hash,
            )

    def reserve_concurrently():
        with ThreadPoolExecutor(max_workers=request_count) as pool:
            return list(
                pool.map(
                    lambda _: reserve(request_hash, synchronize=True),
                    range(request_count),
                )
            )

    reservations = reserve_concurrently()
    image_id = reservations[0].image_id
    assert {reservation.image_id for reservation in reservations} == {image_id}
    assert {reservation.status for reservation in reservations} == {"uploading"}
    object_keys = [
        reservation.object_key for reservation in reservations if reservation.object_key
    ]
    assert len(object_keys) == 1
    print(
        "MySQL image upload: five concurrent requests reserved one image and one uploader."
    )

    with open_mysql() as connection:
        mark_image_upload_failed(
            connection, household_id=household_id, image_id=image_id
        )

    retries = reserve_concurrently()
    assert {reservation.image_id for reservation in retries} == {image_id}
    assert {reservation.status for reservation in retries} == {"uploading"}
    assert [
        reservation.object_key for reservation in retries if reservation.object_key
    ] == object_keys
    print(
        "MySQL image upload: five retries reclaimed the same image and object key once."
    )

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM household_image WHERE household_id = %s",
            (str(household_id),),
        )
        assert cursor.fetchone() == (1,)
        assert (
            read_stored_fridge_key(
                connection, household_id=household_id, image_id=UUID(image_id)
            )
            is None
        )
        assert mark_image_stored(
            connection, household_id=household_id, image_id=image_id
        )

    replay = reserve(request_hash)
    assert (replay.image_id, replay.status, replay.object_key) == (
        image_id,
        "stored",
        None,
    )
    print("MySQL image upload: replay returned the stored image without an upload key.")

    try:
        reserve(sha256(b"different photo bytes").digest())
    except ImageUploadKeyConflict:
        print(
            "MySQL image upload: the same request key rejected different photo bytes."
        )
    else:
        raise AssertionError("The same request key accepted different photo bytes")

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        member_id = str(uuid4())
        other_household_id = uuid4()
        cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (member_id,))
        cursor.execute(
            "INSERT INTO household (id, display_name) VALUES (%s, 'CI other household')",
            (str(other_household_id),),
        )
        cursor.execute(
            "INSERT INTO household_membership (household_id, user_id, role) "
            "VALUES (%s, %s, 'parent')",
            (str(other_household_id), member_id),
        )
        lookup = {"household_id": household_id, "image_id": UUID(image_id)}
        assert read_stored_fridge_key(connection, **lookup) == object_keys[0]
        assert (
            read_stored_fridge_key(
                connection, household_id=other_household_id, image_id=UUID(image_id)
            )
            is None
        )
        other_type = reserve_image_upload(
            connection,
            household_id=household_id,
            user_id=user_id,
            image_type="plate_after",
            request_key=uuid4(),
            request_hash=request_hash,
        )
        assert mark_image_stored(
            connection, household_id=household_id, image_id=other_type.image_id
        )
        assert (
            read_stored_fridge_key(
                connection, household_id=household_id, image_id=UUID(other_type.image_id)
            )
            is None
        )
        print("MySQL fridge photo: only stored fridge images in the job household are readable.")
        assert read_image_status(connection, **lookup, user_id=user_id) == (
            "fridge",
            "stored",
        )
        assert read_image_status(connection, **lookup, user_id=member_id) is None
        assert (
            read_image_status(
                connection,
                household_id=other_household_id,
                image_id=UUID(image_id),
                user_id=member_id,
            )
            is None
        )
        assert (
            read_image_status(
                connection, household_id=household_id, image_id=uuid4(), user_id=user_id
            )
            is None
        )
        cursor.execute(
            "INSERT INTO household_membership (household_id, user_id, role) "
            "VALUES (%s, %s, 'member')",
            (str(household_id), member_id),
        )
        assert read_image_status(connection, **lookup, user_id=member_id) == (
            "fridge",
            "stored",
        )
        cursor.execute(
            "UPDATE household_membership SET revoked_at = UTC_TIMESTAMP(6) "
            "WHERE household_id = %s AND user_id = %s",
            (str(household_id), member_id),
        )
        assert read_image_status(connection, **lookup, user_id=member_id) is None

        assert (
            read_image_content_key(connection, **lookup, user_id=user_id)
            == object_keys[0]
        )
        assert read_image_content_key(connection, **lookup, user_id=member_id) is None
        assert (
            read_image_content_key(
                connection,
                household_id=other_household_id,
                image_id=UUID(image_id),
                user_id=member_id,
            )
            is None
        )

        plate = reserve_image_upload(
            connection,
            household_id=household_id,
            user_id=user_id,
            image_type="plate_after",
            request_key=uuid4(),
            request_hash=request_hash,
        )
        plate_lookup = {"household_id": household_id, "image_id": UUID(plate.image_id)}
        assert (
            read_image_content_key(connection, **plate_lookup, user_id=user_id) is None
        )
        finalized_key = f"images/{household_id}/plate_after/{plate.image_id}/finalized"
        cursor.execute(
            "UPDATE household_image SET status = 'finalized', finalized_object_key = %s "
            "WHERE id = %s",
            (finalized_key, plate.image_id),
        )
        assert (
            read_image_content_key(connection, **plate_lookup, user_id=user_id)
            == finalized_key
        )

    print(
        "MySQL image content: original and finalized keys respect state and household access."
    )

    print(
        "MySQL image status: active membership, missing images, and household isolation verified."
    )

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            "UPDATE household_membership SET revoked_at = NULL "
            "WHERE household_id = %s AND user_id = %s",
            (str(household_id), member_id),
        )
        for candidate, error_type in [
            ({**plate_lookup, "user_id": member_id}, ImageDeletionForbidden),
            (
                {
                    **plate_lookup,
                    "household_id": other_household_id,
                    "user_id": member_id,
                },
                ImageHouseholdNotFound,
            ),
        ]:
            try:
                begin_image_deletion(connection, **candidate)
            except error_type:
                pass
            else:
                raise AssertionError("Unauthorized photo deletion was allowed")

        busy = reserve_image_upload(
            connection,
            household_id=household_id,
            user_id=user_id,
            image_type="fridge",
            request_key=uuid4(),
            request_hash=request_hash,
        )
        try:
            begin_image_deletion(
                connection,
                household_id=household_id,
                image_id=UUID(busy.image_id),
                user_id=user_id,
            )
        except ImageDeletionConflict:
            pass
        else:
            raise AssertionError("Deleting an active upload was allowed")

        keys = (plate.object_key, finalized_key)
        assert begin_image_deletion(connection, **plate_lookup, user_id=user_id) == keys
        assert read_image_status(connection, **plate_lookup, user_id=user_id) == (
            "plate_after",
            "deleting",
        )
        assert (
            read_image_content_key(connection, **plate_lookup, user_id=user_id) is None
        )
        assert begin_image_deletion(connection, **plate_lookup, user_id=user_id) == keys
        finish_image_deletion(connection, **plate_lookup)
        finish_image_deletion(connection, **plate_lookup)
        assert begin_image_deletion(connection, **plate_lookup, user_id=user_id) == ()

    print(
        "MySQL image deletion: parent access, blocked content, and repeat deletion verified."
    )

    with open_mysql() as connection:
        photo = reserve_image_upload(
            connection,
            household_id=household_id,
            user_id=user_id,
            image_type="plate_after",
            request_key=uuid4(),
            request_hash=request_hash,
        )
        assert mark_image_stored(
            connection, household_id=household_id, image_id=photo.image_id
        )

    jpeg = BytesIO()
    Image.new("RGB", (96, 96), "blue").save(jpeg, format="JPEG")
    jpeg.seek(0)
    storage = Mock()
    storage.get_object.return_value = {"Body": jpeg}
    storage.delete_object.side_effect = [
        OSError("storage temporarily unavailable"),
        None,
    ]
    finalization = {
        "household_id": household_id,
        "crop": CalendarCrop(0.25, 0.25, 0.5, 0.5),
        "s3": storage,
        "bucket": "ci-photo-bucket",
    }
    try:
        finalize_plate_image(photo.image_id, **finalization)
    except OSError:
        pass
    else:
        raise AssertionError("A storage failure did not interrupt plate finalization")

    lookup = {
        "household_id": household_id,
        "image_id": UUID(photo.image_id),
        "user_id": user_id,
    }
    with open_mysql() as connection:
        assert read_image_status(connection, **lookup) == ("plate_after", "finalizing")
        assert read_image_content_key(connection, **lookup) is None

    finalization["crop"] = None
    expected = {"image_id": photo.image_id, "status": "finalized"}
    assert finalize_plate_image(photo.image_id, **finalization) == expected
    assert finalize_plate_image(photo.image_id, **finalization) == expected
    storage.get_object.assert_called_once()
    storage.put_object.assert_called_once()
    assert storage.delete_object.call_count == 2
    with open_mysql() as connection:
        assert read_image_status(connection, **lookup) == ("plate_after", "finalized")
        assert read_image_content_key(connection, **lookup).endswith("/calendar")
    print(
        "MySQL plate finalization: derivative survives an interrupted original deletion."
    )

    with open_mysql() as connection:
        photo = reserve_image_upload(
            connection,
            household_id=household_id,
            user_id=user_id,
            image_type="plate_after",
            request_key=uuid4(),
            request_hash=request_hash,
        )
        assert mark_image_stored(
            connection, household_id=household_id, image_id=photo.image_id
        )
    storage.reset_mock()
    storage.delete_object.side_effect = [
        None,
        OSError("original deletion failed"),
        None,
        None,
    ]
    lookup["image_id"] = UUID(photo.image_id)

    try:
        finalize_plate_image(photo.image_id, **finalization)
    except OSError:
        pass
    else:
        raise AssertionError("Original deletion failure was not reported")
    with open_mysql() as connection:
        assert read_image_status(connection, **lookup) == ("plate_after", "finalizing")
    expected = {"image_id": photo.image_id, "status": "deleted"}
    assert finalize_plate_image(photo.image_id, **finalization) == expected
    assert finalize_plate_image(photo.image_id, **finalization) == expected
    storage.get_object.assert_not_called()
    storage.put_object.assert_not_called()
    assert storage.delete_object.call_count == 4
    with open_mysql() as connection:
        assert read_image_status(connection, **lookup) == ("plate_after", "deleted")
        assert read_image_content_key(connection, **lookup) is None
    print(
        "MySQL plate finalization: missing crop removes the original and retries safely."
    )

    with open_mysql() as connection:
        schedule = reserve_image_upload(
            connection,
            household_id=household_id,
            user_id=user_id,
            image_type="meal_schedule",
            request_key=uuid4(),
            request_hash=request_hash,
        )
        assert mark_image_stored(
            connection, household_id=household_id, image_id=schedule.image_id
        )

    storage = Mock()
    cleanup = {"s3": storage, "bucket": "ci-photo-bucket"}
    for target, target_household in [
        (schedule.image_id, other_household_id),
        (photo.image_id, household_id),
    ]:
        try:
            delete_schedule_image(target, household_id=target_household, **cleanup)
        except ImageHouseholdNotFound:
            pass
        else:
            raise AssertionError(
                "Schedule cleanup accepted the wrong household or photo type"
            )
    storage.delete_object.assert_not_called()

    storage.delete_object.side_effect = [OSError("temporary S3 failure"), None]
    try:
        delete_schedule_image(schedule.image_id, household_id=household_id, **cleanup)
    except OSError:
        pass
    else:
        raise AssertionError("Schedule cleanup did not report the storage failure")
    lookup = {
        "household_id": household_id,
        "image_id": UUID(schedule.image_id),
        "user_id": user_id,
    }
    with open_mysql() as connection:
        assert read_image_status(connection, **lookup) == ("meal_schedule", "deleting")
        assert read_image_content_key(connection, **lookup) is None

    assert delete_schedule_image(
        schedule.image_id, household_id=household_id, **cleanup
    ) == {
        "deleted": True,
    }
    assert delete_schedule_image(
        schedule.image_id, household_id=household_id, **cleanup
    ) == {
        "deleted": True,
    }
    assert storage.delete_object.call_count == 2
    assert storage.delete_object.call_args.kwargs == {
        "Bucket": "ci-photo-bucket",
        "Key": schedule.object_key,
    }
    with open_mysql() as connection:
        assert read_image_status(connection, **lookup) == ("meal_schedule", "deleted")
    print(
        "MySQL schedule cleanup: type, household, failed deletion and retry verified."
    )

    with open_mysql() as connection:
        tiny_crop_photo = reserve_image_upload(
            connection,
            household_id=household_id,
            user_id=user_id,
            image_type="plate_after",
            request_key=uuid4(),
            request_hash=request_hash,
        )
        assert mark_image_stored(
            connection, household_id=household_id, image_id=tiny_crop_photo.image_id
        )

    jpeg = BytesIO()
    Image.new("RGB", (96, 96), "blue").save(jpeg, format="JPEG")
    jpeg.seek(0)
    storage = Mock()
    storage.get_object.return_value = {"Body": jpeg}
    storage.delete_object.side_effect = [
        None,
        OSError("original deletion failed"),
        None,
        None,
    ]
    finalization = {
        "household_id": household_id,
        "crop": CalendarCrop(0, 0, 0.001, 0.5),
        "s3": storage,
        "bucket": "ci-photo-bucket",
    }
    try:
        finalize_plate_image(tiny_crop_photo.image_id, **finalization)
    except OSError:
        pass
    else:
        raise AssertionError("Original deletion failure was not reported")

    lookup = {
        "household_id": household_id,
        "image_id": UUID(tiny_crop_photo.image_id),
        "user_id": user_id,
    }
    with open_mysql() as connection:
        assert read_image_status(connection, **lookup) == ("plate_after", "deleting")
        assert read_image_content_key(connection, **lookup) is None
    expected = {"image_id": tiny_crop_photo.image_id, "status": "deleted"}
    assert finalize_plate_image(tiny_crop_photo.image_id, **finalization) == expected
    assert finalize_plate_image(tiny_crop_photo.image_id, **finalization) == expected
    storage.get_object.assert_called_once()
    storage.put_object.assert_not_called()
    assert storage.delete_object.call_count == 4
    assert storage.delete_object.call_args.kwargs["Key"] == tiny_crop_photo.object_key
    print(
        "MySQL plate finalization: subpixel crop deletes the original and retries safely."
    )


if __name__ == "__main__":
    main()
