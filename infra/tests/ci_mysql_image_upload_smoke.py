"""Verify image upload idempotency against the disposable CI MySQL database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.household_images import (
    ImageUploadKeyConflict,
    mark_image_stored,
    reserve_image_upload,
)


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

    with ThreadPoolExecutor(max_workers=request_count) as pool:
        pending = [
            pool.submit(reserve, request_hash, synchronize=True)
            for _ in range(request_count)
        ]
        reservations = [future.result() for future in pending]

    image_id = reservations[0].image_id
    assert {reservation.image_id for reservation in reservations} == {image_id}
    assert {reservation.status for reservation in reservations} == {"uploading"}
    assert sum(reservation.object_key is not None for reservation in reservations) == 1

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM household_image WHERE household_id = %s",
            (str(household_id),),
        )
        assert cursor.fetchone() == (1,)
        assert mark_image_stored(
            connection, household_id=household_id, image_id=image_id
        )

    print(
        "MySQL image upload: five concurrent requests reserved one image and one uploader."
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


if __name__ == "__main__":
    main()
