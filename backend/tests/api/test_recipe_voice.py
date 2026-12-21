import hashlib
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import menus, recipe_voice
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.auth.membership_reader import HouseholdMembership
from app.planning import catalog
from app.tools.recipe_tts import RecipeVoiceUnavailable, recipe_step_sentences

BATCH01_REVIEWS = Path(__file__).parent / "fixtures" / "ai_review_batch01.json"
WAV = b"RIFF\x00\x00\x00\x00WAVEfmt test"


@pytest.fixture
def voice_api(monkeypatch):
    household_id = str(uuid4())
    role = {"value": "parent"}

    def user():
        return AuthenticatedUser(
            str(uuid4()),
            frozenset({household_id}),
            (HouseholdMembership(household_id, role["value"]),),
        )

    monkeypatch.setattr(catalog, "AI_REVIEWS", BATCH01_REVIEWS)
    menus._list_tools.cache_clear()
    monkeypatch.setattr(menus, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(
        menus,
        "read_profile_menu_snapshot",
        lambda *a, **kw: (4, {"allergy_status": "known", "allergies": []}),
    )
    monkeypatch.setattr(menus, "read_menu_confirmations", Mock(return_value={}))
    monkeypatch.setattr(menus, "read_favorite_menus", Mock(return_value=(0, [])))
    spoken = Mock(return_value=WAV)
    monkeypatch.setattr(recipe_voice, "step_voice", spoken)
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, user)
    with TestClient(app) as client:
        path = f"/v1/households/{household_id}/menus"
        menu = client.get(path).json()["items"][0]
        detail = client.get(f"{path}/{menu['menu_id']}", params={"version": menu["version"]}).json()
        yield client, f"{path}/{menu['menu_id']}", detail, spoken, role
    menus._list_tools.cache_clear()


def test_step_voice_reads_the_server_sentence_and_supports_etag(voice_api):
    client, path, detail, spoken, _ = voice_api
    sentences = recipe_step_sentences(detail["steps"])
    assert sentences
    # The app shows the beginner guide, so the voice reads that text, not the source step.
    assert detail["steps"]["guide"]["steps"]["common"][0]["text"][:8] in sentences[0]

    result = client.get(f"{path}/steps/1/voice", params={"version": detail["version"]})

    assert result.status_code == 200
    assert result.headers["content-type"] == "audio/wav"
    assert (
        result.headers["x-recipe-voice-sentence-sha256"]
        == hashlib.sha256(sentences[0].encode("utf-8")).hexdigest()
    )
    assert result.content == WAV
    spoken.assert_called_once_with(sentences[0])
    assert sentences[0].startswith("일단계. ")

    again = client.get(
        f"{path}/steps/1/voice",
        params={"version": detail["version"]},
        headers={"If-None-Match": result.headers["etag"]},
    )
    assert again.status_code == 304
    assert (
        again.headers["x-recipe-voice-sentence-sha256"]
        == result.headers["x-recipe-voice-sentence-sha256"]
    )
    assert spoken.call_count == 1


def test_step_voice_errors_let_the_app_use_the_device_voice(voice_api):
    client, path, detail, spoken, role = voice_api
    count = len(recipe_step_sentences(detail["steps"]))

    missing = client.get(f"{path}/steps/{count + 1}/voice")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "RECIPE_STEP_NOT_FOUND"

    stale = client.get(f"{path}/steps/1/voice", params={"version": detail["version"] + 1})
    assert stale.status_code == 409

    spoken.side_effect = RecipeVoiceUnavailable
    unavailable = client.get(f"{path}/steps/1/voice")
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "RECIPE_VOICE_UNAVAILABLE"

    assert client.get(f"{path}/steps/0/voice").status_code == 422

    role["value"] = "member"
    assert client.get(f"{path}/steps/1/voice").status_code == 403
