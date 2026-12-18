import hmac
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import jwt
from jwt.exceptions import InvalidTokenError

ACCESS_TOKEN_TTL_SECONDS = 900
_ALGORITHM = "HS256"
_AUDIENCE = "oneeat-api"
_TOKEN_TYPE = "at+jwt"
_REFRESH_ROTATION_LABEL = b"oneeat-refresh-rotation-v1"


class InvalidAccessToken(ValueError):
    """The OneEat access token failed validation."""


class AccessTokenService:
    def __init__(self, signing_key: bytes, *, issuer: str):
        if len(signing_key) != 32:
            raise ValueError("The access token signing key must contain 32 bytes")
        if not issuer.strip():
            raise ValueError("The access token issuer is required")
        self._signing_key = signing_key
        self._issuer = issuer

    @classmethod
    def from_key_file(cls, path: Path, *, issuer: str) -> "AccessTokenService":
        return cls(path.read_bytes(), issuer=issuer)

    def refresh_rotation_key(self) -> bytes:
        """A key separate from the JWT signing key, used to derive refresh-token successors."""
        return hmac.new(self._signing_key, _REFRESH_ROTATION_LABEL, sha256).digest()

    def issue(self, user_id: str) -> str:
        user_id = str(UUID(user_id))
        now = datetime.now(UTC)
        return jwt.encode(
            {
                "iss": self._issuer,
                "aud": _AUDIENCE,
                "sub": user_id,
                "iat": now,
                "exp": now + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS),
                "jti": str(uuid4()),
            },
            self._signing_key,
            algorithm=_ALGORITHM,
            headers={"typ": _TOKEN_TYPE},
        )

    def verify(self, token: str) -> str:
        if not token or len(token) > 8192:
            raise InvalidAccessToken("Invalid access token")
        try:
            header = jwt.get_unverified_header(token)
            if header.get("typ") != _TOKEN_TYPE:
                raise InvalidAccessToken("Invalid access token type")
            claims = jwt.decode(
                token,
                self._signing_key,
                algorithms=[_ALGORITHM],
                audience=_AUDIENCE,
                issuer=self._issuer,
                options={
                    "require": ["iss", "aud", "sub", "iat", "exp", "jti"],
                    "strict_aud": True,
                },
            )
            return str(UUID(claims["sub"]))
        except (InvalidTokenError, ValueError) as error:
            raise InvalidAccessToken("Invalid access token") from error
