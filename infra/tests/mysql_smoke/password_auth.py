"""Check username credential persistence against the disposable MySQL in CI."""

from uuid import uuid4

from app.auth.password_store import (
    PasswordAttemptsExceeded,
    UsernameTaken,
    authenticate_password_user,
    register_password_user,
)
from app.db.connection import open_mysql

username = f"smoke_{uuid4().hex[:12]}"
password = "disposable-smoke-password"
with open_mysql() as connection:
    user_id = register_password_user(connection, username, password)
    try:
        assert authenticate_password_user(connection, username, password) == user_id
        for _ in range(10):
            assert authenticate_password_user(connection, username, "wrong") is None
        try:
            authenticate_password_user(connection, username, password)
        except PasswordAttemptsExceeded:
            pass
        else:
            raise AssertionError("Account attempt limit was not applied")
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE username_credential SET login_window_started_at="
                "UTC_TIMESTAMP(6) - INTERVAL 6 MINUTE WHERE user_id=%s",
                (user_id,),
            )
        connection.commit()
        assert authenticate_password_user(connection, username, password) == user_id
        try:
            register_password_user(connection, username, password)
        except UsernameTaken:
            pass
        else:
            raise AssertionError("Duplicate username was accepted")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT password_hash FROM username_credential WHERE user_id=%s", (user_id,)
            )
            (encoded,) = cursor.fetchone()
            assert encoded.startswith("scrypt-v1:") and password not in encoded
    finally:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM username_credential WHERE user_id=%s", (user_id,))
            cursor.execute("DELETE FROM app_user WHERE id=%s", (user_id,))
        connection.commit()
print("username credential smoke ok")
