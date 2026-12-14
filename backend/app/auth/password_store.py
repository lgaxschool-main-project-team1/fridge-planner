"""Username credentials for the same app users used by Kakao authentication."""

from hashlib import scrypt
from hmac import compare_digest
from secrets import token_bytes
from threading import BoundedSemaphore
from uuid import uuid4

from pymysql.err import IntegrityError

# Limit memory used by concurrent password calculations in each API process.
_hash_slots = BoundedSemaphore(2)


class UsernameTaken(ValueError):
    pass


def _derive(password: str, salt: bytes) -> bytes:
    with _hash_slots:
        return scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 << 20)


def hash_password(password: str) -> str:
    salt = token_bytes(16)
    return f"scrypt-v1:{salt.hex()}:{_derive(password, salt).hex()}"


def verify_password(password: str, encoded: str | None) -> bool:
    # Unknown usernames still perform the same password calculation.
    if encoded is None:
        _derive(password, bytes(16))
        return False
    algorithm, salt, expected = encoded.split(":")
    return algorithm == "scrypt-v1" and compare_digest(
        _derive(password, bytes.fromhex(salt)), bytes.fromhex(expected)
    )


def register_password_user(connection, username: str, password: str) -> str:
    user_id = str(uuid4())
    encoded = hash_password(password)
    connection.begin()
    try:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))
            try:
                cursor.execute(
                    "INSERT INTO username_credential (username,user_id,password_hash)"
                    " VALUES (%s,%s,%s)",
                    (username, user_id, encoded),
                )
            except IntegrityError as error:
                if error.args[0] == 1062:
                    raise UsernameTaken from error
                raise
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return user_id


def authenticate_password_user(connection, username: str, password: str) -> str | None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT user_id,password_hash FROM username_credential WHERE username=%s",
            (username,),
        )
        row = cursor.fetchone()
    return row[0] if verify_password(password, row[1] if row else None) and row else None
