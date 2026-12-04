"""Authenticated search over the NEIS elementary-school directory."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.tools.neis_schools import SchoolDirectoryUnavailable, search_schools

router = APIRouter(prefix="/v1", tags=["schools"])


class SchoolSummary(BaseModel):
    school_id: str
    name: str
    office_code: str
    region: str


class SchoolSearchResponse(BaseModel):
    items: list[SchoolSummary]
    next_page: int | None


@router.get(
    "/schools",
    response_model=SchoolSearchResponse,
    responses=documented_errors(401, 503),
)
def list_schools(
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    q: Annotated[str, Query(min_length=2, max_length=100)],
    office_code: Annotated[str | None, Query(pattern=r"^[A-Z][0-9]{2}$")] = None,
    page: Annotated[int, Query(ge=1, le=100)] = 1,
) -> SchoolSearchResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    query = " ".join(q.split())
    if len(query) < 2:
        return api_error(
            422, "VALIDATION_ERROR", "학교 이름을 두 글자 이상 입력해 주세요.", no_store=True
        )
    try:
        rows, has_more = search_schools(query, office_code, page)
    except SchoolDirectoryUnavailable:
        return api_error(
            503,
            "SCHOOL_DIRECTORY_UNAVAILABLE",
            "학교 검색을 잠시 후 다시 시도해 주세요.",
            no_store=True,
        )
    response.headers["Cache-Control"] = "no-store"
    return SchoolSearchResponse(
        items=[SchoolSummary(**row) for row in rows],
        next_page=page + 1 if has_more and page < 100 else None,
    )
