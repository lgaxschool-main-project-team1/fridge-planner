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


class PasswordBusy(RuntimeError):
    pass


class PasswordAttemptsExceeded(RuntimeError):
    pass


def _derive(password: str, salt: bytes) -> bytes:
    return scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 << 20)


def _take_hash_slot() -> None:
    if not _hash_slots.acquire(blocking=False):
        raise PasswordBusy


def hash_password(password: str) -> str:
    _take_hash_slot()
    try:
        salt = token_bytes(16)
        return f"scrypt-v1:{salt.hex()}:{_derive(password, salt).hex()}"
    finally:
        _hash_slots.release()


def verify_password(password: str, encoded: str | None) -> bool:
    # Match hashing cost for unknown users and corrupt credential rows.
    try:
        algorithm, salt_hex, expected_hex = (encoded or "").split(":")
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(expected_hex)
        if algorithm != "scrypt-v1" or len(salt) != 16 or len(expected) != 64:
            raise ValueError
    except ValueError:
        _derive(password, bytes(16))
        return False
    return compare_digest(_derive(password, salt), expected)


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


def _reserve_login_attempt(connection, username: str):
    """Reserve a slot before hashing, including concurrent attempts from other IPs."""
    connection.begin()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT user_id,password_hash,login_attempt_count,"
                " login_window_started_at > UTC_TIMESTAMP(6) - INTERVAL 5 MINUTE"
                " FROM username_credential WHERE username=%s FOR UPDATE",
                (username,),
            )
            row = cursor.fetchone()
            if row is not None:
                user_id, _, attempts, active = row
                if active and attempts >= 10:
                    raise PasswordAttemptsExceeded
                if active:
                    cursor.execute(
                        "UPDATE username_credential SET login_attempt_count=login_attempt_count+1"
                        " WHERE user_id=%s",
                        (user_id,),
                    )
                else:
                    cursor.execute(
                        "UPDATE username_credential SET login_attempt_count=1,"
                        " login_window_started_at=UTC_TIMESTAMP(6) WHERE user_id=%s",
                        (user_id,),
                    )
        connection.commit()
        return row[:2] if row is not None else None
    except Exception:
        connection.rollback()
        raise


def authenticate_password_user(connection, username: str, password: str) -> str | None:
    _take_hash_slot()
    try:
        row = _reserve_login_attempt(connection, username)
        if not verify_password(password, row[1] if row else None) or row is None:
            return None
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE username_credential SET login_attempt_count=0,"
                " login_window_started_at=NULL WHERE user_id=%s",
                (row[0],),
            )
        connection.commit()
        return row[0]
    finally:
        _hash_slots.release()
