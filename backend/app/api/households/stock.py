"""Parent-facing registration for current ingredient availability."""

import logging
import os
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from typing import Annotated, Literal
from unicodedata import normalize
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, File, Form, Header, Path, Query, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.consents import ServiceConsentRequired, require_service_consent
from app.db.households.images import read_stored_fridge_key
from app.db.households.profiles import ProfileForbidden, ProfileNotFound
from app.db.households.stock import (
    RecipeStockUseUnavailable,
    StockEntry,
    StockVersionConflict,
    apply_recipe_stock_use,
    read_recipe_stock_use,
    read_stock,
    write_stock,
)
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.dispatch import publish_job
from app.planning.catalog import load_catalog
from app.tools.images.storage import photo_s3_client
from app.tools.stock_video import (
    MAX_VIDEO_BYTES,
    MAX_VIDEOS,
    VIDEO_CONSENT_VERSION,
    video_object_key,
)

router = APIRouter(prefix="/v1/households/{hid}/stock", tags=["households"])
logger = logging.getLogger(__name__)
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
IngredientId = Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]


Unit = Literal["g", "개"]


class StockQuantity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
    unit: Unit

    @model_validator(mode="after")
    def whole_counts(self):
        if self.unit == "개" and self.value != self.value.to_integral_value():
            raise ValueError("stock counts must be whole numbers")
        return self


class StockUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: Annotated[bool, Field(strict=True)]
    expected_version: Annotated[int, Field(strict=True, ge=0, lt=2**63 - 1)]
    quantity: StockQuantity | None = None

    @model_validator(mode="after")
    def amount_requires_presence(self):
        if self.quantity is not None and not self.present:
            raise ValueError("stock quantity requires present")
        return self


class IngredientOption(BaseModel):
    ingredient_id: str
    name: str


class StockItem(IngredientOption):
    present: bool
    checked_at: datetime
    version: int
    origin: Literal["parent"]
    state: Literal["recent", "stale", "estimated"]
    quantity: float | None = None
    quantity_unit: Unit | None = None
    quantity_checked_at: datetime | None = None
    quantity_estimated: bool = False


class StockDeduction(BaseModel):
    ingredient_id: str
    unit: Unit
    used: float
    remaining: float


class RecipeUseConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: Annotated[bool, Field(strict=True)]

    @model_validator(mode="after")
    def require_confirmation(self):
        if not self.confirmed:
            raise ValueError("recipe stock use requires confirmation")
        return self


class RecipeUseReceipt(BaseModel):
    plan_id: UUID
    deductions: list[StockDeduction]


class StockScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: UUID


class StockScanAccepted(BaseModel):
    job_id: UUID
    status: Literal["queued"] = "queued"


class StockVideoUploaded(BaseModel):
    video_id: UUID
    status: Literal["stored"] = "stored"


class StockVideoScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_ids: Annotated[list[UUID], Field(min_length=1, max_length=MAX_VIDEOS)]
    video_consent_version: str | None = None

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.video_ids)) != len(self.video_ids):
            raise ValueError("video_ids must be unique")
        return self


class StockList(BaseModel):
    stock_status: Literal["ok", "empty"]
    items: list[StockItem]


@cache
def _ingredient_names() -> dict[str, str]:
    return {
        ingredient_id: item["name"]
        for ingredient_id, item in load_catalog(include_imported=True).ingredients.items()
    }


def _name_key(name: str) -> str:
    return "".join(normalize("NFKC", name).casefold().split())


def _access_error(household_id: str, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if household_id not in user.household_ids:
        return _not_found()
    if not user.is_parent_in(household_id):
        return _parent_required()
    return None


def _not_found() -> JSONResponse:
    return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)


def _parent_required() -> JSONResponse:
    return api_error(403, "FORBIDDEN", "부모만 등록 재고를 관리할 수 있습니다.", no_store=True)


def _unavailable() -> JSONResponse:
    logger.warning("Household stock store unavailable")
    return api_error(
        503, "STOCK_STORE_UNAVAILABLE", "등록 재고를 불러오지 못했어요.", no_store=True
    )


def _item(entry: StockEntry, names: dict[str, str], now: datetime) -> StockItem:
    return StockItem(
        ingredient_id=entry.ingredient_id,
        name=names.get(entry.ingredient_id, entry.ingredient_id),
        present=entry.present,
        checked_at=entry.checked_at,
        version=entry.version,
        origin=entry.origin,
        state=entry.state_at(now),
        quantity=float(entry.quantity) if entry.quantity is not None else None,
        quantity_unit=entry.quantity_unit,
        quantity_checked_at=entry.quantity_checked_at,
        quantity_estimated=entry.quantity_estimated,
    )


@router.get("", response_model=StockList, responses=documented_errors(401, 403, 404, 503))
def list_stock(hid: UUID, response: Response, user: User) -> StockList | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            entries = read_stock(connection, str(hid))
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    names, now = _ingredient_names(), datetime.now(UTC)
    response.headers["Cache-Control"] = "no-store"
    return StockList(
        stock_status="ok" if entries else "empty",
        items=[_item(entry, names, now) for entry in entries],
    )


@router.get(
    "/ingredients",
    response_model=list[IngredientOption],
    responses=documented_errors(401, 403, 404),
)
def search_stock_ingredients(
    hid: UUID,
    response: Response,
    user: User,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[IngredientOption] | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    query = _name_key(q)
    # Alias only in search. Allergen evidence and stock versions belong to each original ID.
    synonym = {"계란": "달걀", "달걀": "계란"}.get(query)
    matched = [
        IngredientOption(ingredient_id=ingredient_id, name=name)
        for ingredient_id, name in _ingredient_names().items()
        if query and (query in _name_key(name) or _name_key(name) == synonym)
    ]
    matched.sort(
        key=lambda option: (_name_key(option.name) != query, option.name, option.ingredient_id)
    )
    response.headers["Cache-Control"] = "no-store"
    return matched[:limit]


def _plan_not_found():
    return api_error(404, "PLAN_NOT_FOUND", "저녁 계획을 찾을 수 없어요.", no_store=True)


@router.get(
    "/recipe-use/{plan_id}",
    response_model=RecipeUseReceipt | None,
    responses=documented_errors(401, 403, 404, 503),
)
def get_recipe_stock_use(hid: UUID, plan_id: UUID, response: Response, user: User):
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            receipt = read_recipe_stock_use(connection, str(hid), str(plan_id))
    except ProfileNotFound:
        return _plan_not_found()
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return receipt


@router.put(
    "/recipe-use/{plan_id}",
    response_model=RecipeUseReceipt,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def confirm_recipe_stock_use(
    hid: UUID, plan_id: UUID, confirmation: RecipeUseConfirm, response: Response, user: User
):
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            receipt = apply_recipe_stock_use(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                plan_id=str(plan_id),
                today=datetime.now(ZoneInfo("Asia/Seoul")).date(),
            )
    except ProfileNotFound:
        return _plan_not_found()
    except ProfileForbidden:
        return _parent_required()
    except RecipeStockUseUnavailable:
        return api_error(
            409,
            "RECIPE_STOCK_USE_UNAVAILABLE",
            "오늘 승인한 조리 계획의 사용량만 반영할 수 있어요.",
            no_store=True,
        )
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return receipt


@router.put(
    "/{ingredient_id}",
    response_model=StockItem,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def update_stock(
    hid: UUID, ingredient_id: IngredientId, request: StockUpdate, response: Response, user: User
) -> StockItem | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    names = _ingredient_names()
    if ingredient_id not in names:
        return api_error(404, "INGREDIENT_NOT_FOUND", "재료를 찾을 수 없습니다.", no_store=True)
    try:
        with open_mysql() as connection:
            entry = write_stock(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                ingredient_id=ingredient_id,
                present=request.present,
                expected_version=request.expected_version,
                **(
                    {"amount": (request.quantity.value, request.quantity.unit)}
                    if request.quantity
                    else {}
                ),
            )
    except ProfileNotFound:
        return _not_found()
    except ProfileForbidden:
        return _parent_required()
    except StockVersionConflict:
        return api_error(409, "VERSION_CONFLICT", "등록 재고를 다시 조회해 주세요.", no_store=True)
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return _item(entry, names, datetime.now(UTC))


STOCK_SCAN_ROUTE = "/v1/households/{hid}/stock/scans"


@router.post(
    "/scans",
    status_code=202,
    response_model=StockScanAccepted,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def start_stock_scan(
    hid: UUID,
    request: StockScanRequest,
    response: Response,
    user: User,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StockScanAccepted | JSONResponse:
    """Read one stored fridge photo for ingredient suggestions (#329, parent only).

    The job only suggests names; stock changes when the parent saves each
    ingredient with ``PUT /stock/{ingredient_id}``.
    """
    if error := _access_error(str(hid), user):
        return error
    assert user is not None
    # A0 photo registration is off for the 12/14 demo (#352, #338 p.38). Off reads as
    # "no such route" so the app hides nothing it can still reach.
    if os.environ.get("ONEEAT_STOCK_SCAN", "").strip().lower() != "on":
        return api_error(404, "NOT_FOUND", "요청한 경로를 찾을 수 없습니다.", no_store=True)
    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )
    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(
            503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.", no_store=True
        )
    payload = {"image_id": str(request.image_id)}

    def prepare_new_job(connection):
        # Same gate as the dinner plan start: no new photo job without service consent
        # (#362). The Worker checks again before reading the photo.
        with closing(connection.cursor()) as cursor:
            require_service_consent(cursor, str(hid), lock=True)
        return payload

    try:
        with open_mysql() as connection:
            if (
                read_stored_fridge_key(connection, household_id=hid, image_id=request.image_id)
                is None
            ):
                return api_error(
                    404, "IMAGE_NOT_FOUND", "냉장고 사진을 찾을 수 없습니다.", no_store=True
                )
            job_id, created = create_job_once(
                connection,
                household_id=str(hid),
                created_by=user.user_id,
                request_path=STOCK_SCAN_ROUTE,
                idempotency_key=request_key,
                graph="stock_scan",
                request_payload=payload,
                prepare_new_job=prepare_new_job,
            )
    except ServiceConsentRequired:
        return api_error(
            403, "SERVICE_CONSENT_REQUIRED", "서비스 이용 동의가 필요합니다.", no_store=True
        )
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except (MySQLError, OSError):
        logger.exception("Stock scan job store unavailable")
        return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)
    if created:
        try:
            publish_job(job_id)
        except Exception as error:
            # The queued job is committed; dispatch recovery republishes it.
            logger.warning(
                "stock scan dispatch deferred job_id=%s exception_type=%s",
                job_id,
                type(error).__name__,
            )
    response.headers["Cache-Control"] = "no-store"
    return StockScanAccepted(job_id=UUID(job_id))


STOCK_VIDEO_ROUTE = "/v1/households/{hid}/stock/video-scans"
_VIDEO_NAMESPACE = UUID("6f1d4a52-5c3e-4b8e-9d0a-2b7c1e5f8a31")


def _video_enabled() -> bool:
    # #125 (가) fridge video import; off reads as "no such route" like the photo scan.
    return os.environ.get("ONEEAT_STOCK_VIDEO", "").strip().lower() == "on"


def _looks_like_video(head: bytes) -> bool:
    """MP4/MOV (ISO base media): the first box is ``ftyp``. Decoding happens in the Worker."""
    return len(head) >= 12 and head[4:8] == b"ftyp"


def _video_consent_required() -> JSONResponse:
    return api_error(
        403,
        "VIDEO_CONSENT_REQUIRED",
        "영상 외부 처리 안내를 확인하고 동의해 주세요.",
        no_store=True,
    )


@router.post(
    "/videos",
    status_code=201,
    response_model=StockVideoUploaded,
    responses=documented_errors(401, 403, 404, 413, 415, 503),
)
def upload_stock_video(
    hid: UUID,
    response: Response,
    user: User,
    file: Annotated[UploadFile, File()],
    video_consent_version: Annotated[str | None, Form()] = None,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StockVideoUploaded | JSONResponse:
    """Store one fridge video privately for ``POST /stock/video-scans`` (#125 (가), parent only).

    The original is deleted by the Worker after the read. The same key stores the same
    ``video_id`` again, so a retried upload does not leave a second copy.
    """
    if error := _access_error(str(hid), user):
        return error
    assert user is not None
    if not _video_enabled():
        return api_error(404, "NOT_FOUND", "요청한 경로를 찾을 수 없습니다.", no_store=True)
    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )
    bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
    if not bucket:
        return api_error(
            503, "VIDEO_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )
    if video_consent_version != VIDEO_CONSENT_VERSION:
        return _video_consent_required()
    data = file.file.read(MAX_VIDEO_BYTES + 1)
    if len(data) > MAX_VIDEO_BYTES:
        return api_error(413, "VIDEO_TOO_LARGE", "영상은 50MB까지 올릴 수 있어요.", no_store=True)
    if not _looks_like_video(data[:12]):
        return api_error(415, "UNSUPPORTED_VIDEO", "mp4·mov 영상만 올릴 수 있어요.", no_store=True)
    try:
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            require_service_consent(cursor, str(hid))
    except ServiceConsentRequired:
        return api_error(
            403, "SERVICE_CONSENT_REQUIRED", "서비스 이용 동의가 필요합니다.", no_store=True
        )
    except (MySQLError, OSError):
        return _unavailable()
    video_id = uuid5(_VIDEO_NAMESPACE, f"{hid}:{request_key}")
    try:
        photo_s3_client().put_object(
            Bucket=bucket,
            Key=video_object_key(str(hid), str(video_id)),
            Body=data,
            ContentType="video/mp4",
            CacheControl="private, no-store",
        )
    except (BotoCoreError, ClientError, OSError) as error:
        logger.error("stock video upload unavailable exception_type=%s", type(error).__name__)
        return api_error(
            503, "VIDEO_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )
    response.headers["Cache-Control"] = "no-store"
    return StockVideoUploaded(video_id=video_id)


@router.post(
    "/video-scans",
    status_code=202,
    response_model=StockScanAccepted,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def start_stock_video_scan(
    hid: UUID,
    request: StockVideoScanRequest,
    response: Response,
    user: User,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StockScanAccepted | JSONResponse:
    """Read the uploaded videos in order for in/out suggestions (#125 (가), parent only).

    The job only suggests; stock changes when the parent saves each ingredient with
    ``PUT /stock/{ingredient_id}``.
    """
    if error := _access_error(str(hid), user):
        return error
    assert user is not None
    if not _video_enabled():
        return api_error(404, "NOT_FOUND", "요청한 경로를 찾을 수 없습니다.", no_store=True)
    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )
    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(
            503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.", no_store=True
        )
    bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
    video_ids = [str(video_id) for video_id in request.video_ids]
    if request.video_consent_version != VIDEO_CONSENT_VERSION:
        return _video_consent_required()
    payload = {"video_ids": video_ids, "video_consent_version": VIDEO_CONSENT_VERSION}

    def prepare_new_job(connection):
        with closing(connection.cursor()) as cursor:
            require_service_consent(cursor, str(hid), lock=True)
        client = photo_s3_client()
        for video_id in video_ids:
            client.head_object(Bucket=bucket, Key=video_object_key(str(hid), video_id))
        return payload

    try:
        with open_mysql() as connection:
            job_id, created = create_job_once(
                connection,
                household_id=str(hid),
                created_by=user.user_id,
                request_path=STOCK_VIDEO_ROUTE,
                idempotency_key=request_key,
                graph="stock_video",
                request_payload=payload,
                prepare_new_job=prepare_new_job,
            )
    except ServiceConsentRequired:
        return api_error(
            403, "SERVICE_CONSENT_REQUIRED", "서비스 이용 동의가 필요합니다.", no_store=True
        )
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except ClientError as error:
        if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
            return api_error(
                404, "VIDEO_NOT_FOUND", "냉장고 영상을 찾을 수 없습니다.", no_store=True
            )
        return api_error(
            503, "VIDEO_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )
    except BotoCoreError:
        return api_error(
            503, "VIDEO_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )
    except (MySQLError, OSError):
        logger.exception("Stock video job store unavailable")
        return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)
    if created:
        try:
            publish_job(job_id)
        except Exception as error:
            logger.warning(
                "stock video dispatch deferred job_id=%s exception_type=%s",
                job_id,
                type(error).__name__,
            )
    response.headers["Cache-Control"] = "no-store"
    return StockScanAccepted(job_id=UUID(job_id))
