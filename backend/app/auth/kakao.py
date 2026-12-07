from dataclasses import dataclass
from hmac import compare_digest

import jwt
from jwt import PyJWKClient
from jwt.exceptions import (
    InvalidTokenError,
    PyJWKClientConnectionError,
    PyJWKClientError,
)

KAKAO_ISSUER = "https://kauth.kakao.com"
KAKAO_JWKS_URL = f"{KAKAO_ISSUER}/.well-known/jwks.json"
_CLOCK_SKEW_SECONDS = 30


class InvalidKakaoToken(ValueError):
    """The Kakao ID token failed validation."""


class KakaoKeysUnavailable(RuntimeError):
    """Kakao's signing keys could not be retrieved."""


@dataclass(frozen=True)
class KakaoIdentity:
    issuer: str
    subject: str


class KakaoTokenVerifier:
    def __init__(self, audience: str, *, jwks_client: PyJWKClient | None = None):
        if not audience.strip():
            raise ValueError("Kakao token audience is required")
        self._audience = audience
        self._jwks_client = (
            jwks_client
            if jwks_client is not None
            else PyJWKClient(KAKAO_JWKS_URL, lifespan=300, timeout=5)
        )

    def verify(self, token: str, *, expected_nonce: str) -> KakaoIdentity:
        if not token or len(token) > 8192 or not expected_nonce:
            raise InvalidKakaoToken("Invalid Kakao login input")

        try:
            header = jwt.get_unverified_header(token)
            key_id = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(key_id, str) or not key_id:
                raise InvalidKakaoToken("Invalid Kakao token header")

            signing_key = self._jwks_client.get_signing_key(key_id)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=KAKAO_ISSUER,
                leeway=_CLOCK_SKEW_SECONDS,
                options={
                    "require": ["iss", "sub", "aud", "exp", "iat", "nonce"],
                    "strict_aud": True,
                },
            )
        except PyJWKClientConnectionError as error:
            raise KakaoKeysUnavailable("Kakao signing keys unavailable") from error
        except (InvalidTokenError, PyJWKClientError) as error:
            raise InvalidKakaoToken("Invalid Kakao ID token") from error

        subject = claims["sub"]
        nonce = claims["nonce"]
        if not isinstance(subject, str) or not subject.strip() or len(subject) > 255:
            raise InvalidKakaoToken("Invalid Kakao subject")
        if not isinstance(nonce, str) or not compare_digest(
            nonce.encode("utf-8"), expected_nonce.encode("utf-8")
        ):
            raise InvalidKakaoToken("Kakao login nonce does not match")

        return KakaoIdentity(issuer=KAKAO_ISSUER, subject=subject)
