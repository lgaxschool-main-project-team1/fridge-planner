import os
from contextlib import closing
from hashlib import sha256
from uuid import uuid4

import pytest

from app.auth.kakao import KAKAO_ISSUER, KakaoIdentity
from app.auth.kakao_login_store import (
    InvalidKakaoLoginNonce,
    finish_kakao_login,
    issue_kakao_login_nonce,
)
from app.db.connection import open_mysql

pytestmark = pytest.mark.skipif(
    os.environ.get("ONEEAT_RUN_LOCAL_AUTH_DB_TESTS") != "1",
    reason="Requires the disposable local auth MySQL database",
)


@pytest.fixture
def mysql_connection():
    host = os.environ.get("ONEEAT_MYSQL_HOST", "127.0.0.1")
    port = os.environ.get("ONEEAT_MYSQL_PORT")
    assert host == "127.0.0.1", "로컬 인증 DB에 연결해 주세요."
    assert port == "13307", "로컬 인증 DB 포트 13307을 설정해 주세요."

    with open_mysql() as connection:
        yield connection


def test_consumed_nonce_is_rejected_and_fresh_nonce_reuses_user(mysql_connection):
    identity = KakaoIdentity(issuer=KAKAO_ISSUER, subject=f"pytest-{uuid4()}")
    issued_nonces: list[str] = []
    created_user_ids: set[str] = set()

    try:
        first_nonce = issue_kakao_login_nonce(mysql_connection)
        issued_nonces.append(first_nonce)
        first_user_id = finish_kakao_login(mysql_connection, identity, first_nonce)
        created_user_ids.add(first_user_id)

        with pytest.raises(InvalidKakaoLoginNonce):
            finish_kakao_login(mysql_connection, identity, first_nonce)

        second_nonce = issue_kakao_login_nonce(mysql_connection)
        issued_nonces.append(second_nonce)
        second_user_id = finish_kakao_login(mysql_connection, identity, second_nonce)
        created_user_ids.add(second_user_id)

        assert second_user_id == first_user_id
    finally:
        with closing(mysql_connection.cursor()) as cursor:
            cursor.execute(
                "DELETE FROM auth_identity WHERE issuer = %s AND subject = %s",
                (identity.issuer, identity.subject),
            )
            for user_id in created_user_ids:
                cursor.execute("DELETE FROM app_user WHERE id = %s", (user_id,))
            for nonce in issued_nonces:
                cursor.execute(
                    "DELETE FROM kakao_login_nonce WHERE nonce_hash = %s",
                    (sha256(nonce.encode()).digest(),),
                )


def test_issuing_nonce_removes_expired_challenge_and_keeps_valid_one(mysql_connection):
    expired_hash = sha256(uuid4().bytes).digest()
    valid_hash = sha256(uuid4().bytes).digest()
    cleanup_hashes = [expired_hash, valid_hash]

    try:
        with closing(mysql_connection.cursor()) as cursor:
            cursor.executemany(
                """
                INSERT INTO kakao_login_nonce (nonce_hash, expires_at)
                VALUES (%s, TIMESTAMPADD(SECOND, %s, UTC_TIMESTAMP(6)))
                """,
                [(expired_hash, -86400), (valid_hash, 300)],
            )

        new_nonce = issue_kakao_login_nonce(mysql_connection)
        new_hash = sha256(new_nonce.encode()).digest()
        cleanup_hashes.append(new_hash)

        with closing(mysql_connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT nonce_hash FROM kakao_login_nonce
                WHERE nonce_hash IN (%s, %s, %s)
                """,
                (expired_hash, valid_hash, new_hash),
            )
            assert {row[0] for row in cursor.fetchall()} == {valid_hash, new_hash}
    finally:
        with closing(mysql_connection.cursor()) as cursor:
            cursor.executemany(
                "DELETE FROM kakao_login_nonce WHERE nonce_hash = %s",
                [(nonce_hash,) for nonce_hash in cleanup_hashes],
            )
