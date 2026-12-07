import json
from datetime import UTC, datetime
from unittest.mock import patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm

from app.auth.kakao import (
    KAKAO_ISSUER,
    InvalidKakaoToken,
    KakaoIdentity,
    KakaoTokenVerifier,
)

AUDIENCE = "oneeat-test-app"
KEY_ID = "test-key"
NONCE = "oneeat-test-nonce"


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def verifier(signing_key):
    jwk = json.loads(RSAAlgorithm.to_jwk(signing_key.public_key()))
    jwk.update(kid=KEY_ID, use="sig", alg="RS256")
    client = PyJWKClient("https://example.invalid/jwks")

    with patch.object(client, "fetch_data", return_value={"keys": [jwk]}):
        yield KakaoTokenVerifier(AUDIENCE, jwks_client=client)


@pytest.fixture
def claims():
    now = int(datetime.now(UTC).timestamp())
    return {
        "iss": KAKAO_ISSUER,
        "sub": "kakao-user-123",
        "aud": AUDIENCE,
        "iat": now - 60,
        "exp": now + 300,
        "nonce": NONCE,
    }


def test_verify_accepts_valid_kakao_id_token(verifier, signing_key, claims):
    token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": KEY_ID})

    assert verifier.verify(token, expected_nonce=NONCE) == KakaoIdentity(
        issuer=KAKAO_ISSUER,
        subject="kakao-user-123",
    )


@pytest.mark.parametrize(
    ("claim", "value"),
    [
        ("aud", "another-app"),
        ("aud", [AUDIENCE]),
        ("iss", "https://example.invalid"),
        ("exp", 1),
        ("nonce", "another-nonce"),
    ],
)
def test_verify_rejects_invalid_claim(verifier, signing_key, claims, claim, value):
    claims[claim] = value
    token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": KEY_ID})

    with pytest.raises(InvalidKakaoToken):
        verifier.verify(token, expected_nonce=NONCE)


def test_verify_rejects_non_rs256_algorithm(verifier, claims):
    token = jwt.encode(claims, b"x" * 32, algorithm="HS256", headers={"kid": KEY_ID})

    with pytest.raises(InvalidKakaoToken):
        verifier.verify(token, expected_nonce=NONCE)


@pytest.mark.parametrize(("offset", "accepted"), [(15, True), (45, False)])
def test_verify_allows_only_small_issued_at_clock_skew(
    verifier, signing_key, claims, offset, accepted
):
    claims["iat"] = int(datetime.now(UTC).timestamp()) + offset
    token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": KEY_ID})

    if accepted:
        assert verifier.verify(token, expected_nonce=NONCE).subject == claims["sub"]
    else:
        with pytest.raises(InvalidKakaoToken):
            verifier.verify(token, expected_nonce=NONCE)


@pytest.mark.parametrize(("seconds_ago", "accepted"), [(15, True), (45, False)])
def test_verify_expiration_leeway(verifier, signing_key, claims, seconds_ago, accepted):
    claims["exp"] = int(datetime.now(UTC).timestamp()) - seconds_ago
    token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": KEY_ID})
    if accepted:
        assert verifier.verify(token, expected_nonce=NONCE).subject == claims["sub"]
    else:
        with pytest.raises(InvalidKakaoToken):
            verifier.verify(token, expected_nonce=NONCE)
