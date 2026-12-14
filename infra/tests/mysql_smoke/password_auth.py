"""Check username credential persistence against the disposable MySQL in CI."""

from uuid import uuid4

from app.auth.password_store import (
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
        assert authenticate_password_user(connection, username, "wrong") is None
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
