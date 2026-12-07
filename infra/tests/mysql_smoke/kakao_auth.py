"""Exercise single-use login challenges against CI's disposable MySQL."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

from app.auth.kakao import KAKAO_ISSUER, KakaoIdentity
from app.auth.kakao_login_store import (
    InvalidKakaoLoginNonce,
    finish_kakao_login,
    issue_kakao_login_nonce,
)
from app.db.connection import open_mysql


identity = KakaoIdentity(KAKAO_ISSUER, f"ci-{uuid4()}")
expired = sha256(uuid4().bytes).digest()
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute(
        "INSERT INTO kakao_login_nonce (nonce_hash, expires_at) "
        "VALUES (%s, UTC_TIMESTAMP(6) - INTERVAL 1 DAY)",
        (expired,),
    )
    nonces = [issue_kakao_login_nonce(connection) for _ in range(4)]
    cursor.execute("SELECT 1 FROM kakao_login_nonce WHERE nonce_hash = %s", (expired,))
    assert cursor.fetchone() is None

ready = Barrier(len(nonces))


def login(nonce):
    with open_mysql() as connection:
        ready.wait(timeout=15)
        return finish_kakao_login(connection, identity, nonce)


with ThreadPoolExecutor(max_workers=len(nonces)) as executor:
    users = list(executor.map(login, nonces))

assert len(set(users)) == 1
with open_mysql() as connection:
    try:
        finish_kakao_login(connection, identity, nonces[0])
    except InvalidKakaoLoginNonce:
        pass
    else:
        raise AssertionError("A consumed nonce must be rejected")
    assert finish_kakao_login(connection, identity, issue_kakao_login_nonce(connection)) == users[0]

print("MySQL Kakao login: expired challenges removed, concurrent first login reused one user.")
