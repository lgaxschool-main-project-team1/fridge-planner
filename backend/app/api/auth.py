import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from pymysql.err import MySQLError

from app.api.errors import api_error, documented_errors
from app.auth.access_token import (
    ACCESS_TOKEN_TTL_SECONDS,
    AccessTokenService,
    InvalidAccessToken,
)
from app.auth.kakao import InvalidKakaoToken, KakaoKeysUnavailable, KakaoTokenVerifier
from app.auth.kakao_login_store import (
    InvalidKakaoLoginNonce,
    finish_kakao_login,
    issue_kakao_login_nonce,
)
from app.auth.membership_reader import (
    HouseholdMembership,
    HouseholdRole,
    read_memberships_by_user_id,
)
from app.db.connection import open_mysql

router = APIRouter(prefix="/v1", tags=["auth"])
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    household_ids: frozenset[str]
    households: tuple[HouseholdMembership, ...] = ()

    def is_parent_in(self, household_id: str) -> bool:
        return any(
            membership.household_id == household_id and membership.role == "parent"
            for membership in self.households
        )


class AuthUnavailable(RuntimeError):
    """Authentication configuration or a dependency is unavailable."""


class KakaoChallenge(BaseModel):
    nonce: str


class KakaoLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    id_token: str = Field(min_length=1, max_length=8192)
    nonce: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class LoginResult(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = ACCESS_TOKEN_TTL_SECONDS


class HouseholdResponse(BaseModel):
    household_id: str
    role: HouseholdRole


class CurrentUser(BaseModel):
    user_id: str
    households: list[HouseholdResponse]


@lru_cache(maxsize=1)
def _access_tokens(key_file: str, issuer: str) -> AccessTokenService:
    return AccessTokenService.from_key_file(Path(key_file), issuer=issuer)


@lru_cache(maxsize=1)
def _kakao_verifier(audience: str) -> KakaoTokenVerifier:
    return KakaoTokenVerifier(audience)


def _configured_access_tokens() -> AccessTokenService:
    try:
        return _access_tokens(
            os.environ["ONEEAT_JWT_KEY_FILE"],
            os.environ["ONEEAT_JWT_ISSUER"],
        )
    except (KeyError, OSError, ValueError) as error:
        raise AuthUnavailable from error


def _configured_kakao_verifier() -> KakaoTokenVerifier:
    try:
        return _kakao_verifier(os.environ["ONEEAT_KAKAO_AUDIENCE"])
    except (KeyError, ValueError) as error:
        raise AuthUnavailable from error


def _auth_error(status: int, code: str, message: str) -> JSONResponse:
    return api_error(status, code, message, no_store=True)


async def auth_unavailable_handler(_request: Request, _error: Exception) -> JSONResponse:
    return _auth_error(
        503,
        "AUTH_UNAVAILABLE",
        "로그인을 처리할 수 없습니다. 잠시 후 다시 시도해 주세요.",
    )


def get_authenticated_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthenticatedUser | None:
    if credentials is None:
        return None

    try:
        user_id = _configured_access_tokens().verify(credentials.credentials)
    except InvalidAccessToken:
        return None

    try:
        with open_mysql() as connection:
            user = read_memberships_by_user_id(connection, user_id)
    except (MySQLError, OSError, KeyError, ValueError) as error:
        raise AuthUnavailable from error

    if user is None:
        return None

    return AuthenticatedUser(
        user_id=user.user_id,
        household_ids=frozenset(item.household_id for item in user.households),
        households=user.households,
    )


@router.post(
    "/auth/kakao/challenge", response_model=KakaoChallenge, responses=documented_errors(503)
)
def issue_kakao_challenge(response: Response) -> KakaoChallenge:
    _configured_kakao_verifier()
    _configured_access_tokens()
    try:
        with open_mysql() as connection:
            nonce = issue_kakao_login_nonce(connection)
    except (MySQLError, OSError, KeyError, ValueError) as error:
        raise AuthUnavailable from error

    response.headers["Cache-Control"] = "no-store"
    return KakaoChallenge(nonce=nonce)


@router.post("/auth/kakao", response_model=LoginResult, responses=documented_errors(401, 503))
def login_with_kakao(request: KakaoLoginRequest, response: Response) -> LoginResult | JSONResponse:
    tokens = _configured_access_tokens()
    try:
        identity = _configured_kakao_verifier().verify(
            request.id_token, expected_nonce=request.nonce
        )
        with open_mysql() as connection:
            user_id = finish_kakao_login(connection, identity, request.nonce)
    except (InvalidKakaoToken, InvalidKakaoLoginNonce):
        return _auth_error(401, "KAKAO_LOGIN_REJECTED", "카카오 로그인을 다시 시작해 주세요.")
    except (KakaoKeysUnavailable, MySQLError, OSError, KeyError, ValueError) as error:
        raise AuthUnavailable from error

    response.headers["Cache-Control"] = "no-store"
    return LoginResult(access_token=tokens.issue(user_id))


@router.get("/me", response_model=CurrentUser, responses=documented_errors(401, 503))
def get_me(
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    response: Response,
) -> CurrentUser | JSONResponse:
    if user is None:
        return _auth_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.")

    response.headers["Cache-Control"] = "no-store"
    return CurrentUser(
        user_id=user.user_id,
        households=[
            HouseholdResponse(household_id=item.household_id, role=item.role)
            for item in user.households
        ],
    )
