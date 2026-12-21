"""Serve one reviewed recipe step as speech (Gemini TTS) for the recipe voice mode (#398).

The app falls back to the device's Korean voice on any error, so every failure is a
plain JSON error and never blocks cooking.
"""

import hashlib
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response
from pymysql.err import MySQLError

from app.api import menus
from app.api.errors import api_error, documented_errors
from app.db.households.menu_confirmations import MenuConfirmationVersionConflict
from app.db.households.profiles import ProfileNotFound
from app.tools.recipe_tts import (
    RecipeVoiceUnavailable,
    recipe_step_sentences,
    step_voice,
    voice_tag,
)

router = APIRouter(prefix="/v1/households/{hid}/menus", tags=["menus"])
_CACHE = "private, no-cache"


@router.get(
    "/{menu_id}/steps/{step}/voice",
    response_class=Response,
    responses={
        200: {"content": {"audio/wav": {}}, "description": "단계 문장을 읽은 WAV"},
        304: {"description": "앱에 저장한 음성과 같음"},
        **documented_errors(401, 403, 404, 409, 500, 503),
    },
)
def get_recipe_step_voice(
    hid: UUID,
    menu_id: menus.MenuID,
    step: Annotated[int, Path(ge=1, le=99)],
    user: menus.User,
    version: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    household_id = str(hid)
    if error := menus._access_error(household_id, user):
        return error
    try:
        with menus.open_mysql() as connection:
            connection.begin()
            _, conditions = menus.read_profile_menu_snapshot(connection, household_id=household_id)
            detail = menus._current_detail(conditions, menu_id, version)
    except ProfileNotFound:
        return menus._household_not_found()
    except menus.MenuNotFound:
        return menus._no_menu()
    except MenuConfirmationVersionConflict:
        return menus._version_conflict()
    except (MySQLError, OSError):
        return menus._store_error("MENU_CONFIRMATION_STORE_UNAVAILABLE")
    except (KeyError, TypeError, ValueError):
        return menus._bad_data()

    sentences = recipe_step_sentences(detail.get("steps"))
    if step > len(sentences):
        return api_error(
            404, "RECIPE_STEP_NOT_FOUND", "조리 단계를 찾을 수 없습니다.", no_store=True
        )
    sentence = sentences[step - 1]
    etag = f'"{voice_tag(sentence)}"'
    headers = {
        "ETag": etag,
        "Cache-Control": _CACHE,
        "X-Recipe-Voice-Sentence-Sha256": hashlib.sha256(sentence.encode("utf-8")).hexdigest(),
    }
    if if_none_match == etag:
        return Response(status_code=304, headers=headers)
    try:
        audio = step_voice(sentence)
    except RecipeVoiceUnavailable:
        return api_error(
            503, "RECIPE_VOICE_UNAVAILABLE", "기기 음성으로 읽어 주세요.", no_store=True
        )
    return Response(audio, media_type="audio/wav", headers=headers)
