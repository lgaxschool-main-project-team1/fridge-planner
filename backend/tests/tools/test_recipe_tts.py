import base64
import http.client
import io
import json
import threading
import urllib.error

import pytest

from app.tools import recipe_tts
from app.tools.recipe_tts import RecipeVoiceUnavailable, recipe_step_sentences, sino_number

PCM = b"\x00\x01" * 240


def _response(parts):
    return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": parts}}]}).encode())


@pytest.fixture
def voice_env(monkeypatch, tmp_path):
    # The key file sits outside the cache folder (tests count the .wav files there).
    (tmp_path / "secrets").mkdir()
    key_file = tmp_path / "secrets" / "gemini_api_key"
    key_file.write_text("test-key\n", encoding="utf-8")
    monkeypatch.setenv("ONEEAT_RECIPE_TTS_KEY_FILE", str(key_file))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("ONEEAT_RECIPE_TTS_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("ONEEAT_RECIPE_TTS", "on")
    monkeypatch.delenv("ONEEAT_RECIPE_TTS_MODEL", raising=False)
    monkeypatch.delenv("ONEEAT_RECIPE_TTS_VOICE", raising=False)
    return tmp_path


def test_sino_numbers_match_the_app():
    assert [sino_number(n) for n in (1, 2, 10, 11, 20, 23, 99)] == [
        "일",
        "이",
        "십",
        "십일",
        "이십",
        "이십삼",
        "구십구",
    ]


def test_sentences_follow_the_app_order_with_split_and_labels():
    steps = {
        "common": [{"no": 2, "text": "볶아요."}, {"no": 1, "text": "썰어요."}],
        "adult": [{"no": 1, "text": "고춧가루를 넣어요."}],
        "child": [{"no": 1, "text": "그대로 담아요."}],
        "split": {"after_step": 1, "instruction": "아이 몫을 덜어요."},
    }
    assert recipe_step_sentences(steps) == [
        "일단계. 썰어요.",
        "이단계. 아이 몫 나누기. 아이 몫을 덜어요.",
        "삼단계. 볶아요.",
        "사단계. 어른 몫. 고춧가루를 넣어요.",
        "오단계. 아이 몫. 그대로 담아요.",
    ]


def test_sentences_include_reviewed_cues_in_the_same_step_and_keep_split_order():
    steps = {
        "common": [{"no": 1, "text": "원문 단계"}],
        "split": {"after_step": 1, "instruction": "아이 몫을 덜어요."},
        "guide": {
            "steps": {
                "common": [
                    {
                        "no": 1,
                        "text": "고기를 익혀요.",
                        "cues": ["속까지 완전히 익혀요.", " ", None],
                    }
                ],
                "adult": [{"no": 1, "text": "양념을 넣어요."}],
                "child": [{"no": 1, "text": "달걀을 익혀요.", "cues": ["완전히 익혀요."]}],
            }
        },
    }
    assert recipe_step_sentences(steps) == [
        "일단계. 고기를 익혀요.\n속까지 완전히 익혀요.",
        "이단계. 아이 몫 나누기. 아이 몫을 덜어요.",
        "삼단계. 어른 몫. 양념을 넣어요.",
        "사단계. 아이 몫. 달걀을 익혀요.\n완전히 익혀요.",
    ]


@pytest.mark.parametrize(
    "steps",
    [
        None,
        {"common": "x", "adult": [], "child": []},
        {"common": [{"no": 1, "text": " "}], "adult": [], "child": []},
        {"common": [{"no": 1, "text": "a"}, {"no": 1, "text": "b"}], "adult": [], "child": []},
        {
            "common": [{"no": 1, "text": "a"}],
            "adult": [],
            "child": [],
            "split": {"after_step": 9, "instruction": "x"},
        },
    ],
)
def test_unusable_steps_give_no_sentences(steps):
    assert recipe_step_sentences(steps) == []


def test_pcm_is_wrapped_as_wav_once_and_then_read_from_the_cache(voice_env, monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request)
        data = base64.b64encode(PCM).decode()
        mime = "audio/L16;codec=pcm;rate=24000"
        return _response([{"inlineData": {"mimeType": mime, "data": data}}])

    monkeypatch.setattr(recipe_tts.urllib.request, "urlopen", fake_urlopen)
    first = recipe_tts.step_voice("일단계. 썰어요.")
    second = recipe_tts.step_voice("일단계. 썰어요.")

    assert first == second
    assert first[:4] == b"RIFF" and first[8:12] == b"WAVE" and first.endswith(PCM)
    assert int.from_bytes(first[24:28], "little") == 24000
    assert len(calls) == 1
    request = calls[0]
    assert request.get_header("X-goog-api-key") == "test-key"
    assert "test-key" not in request.full_url
    body = json.loads(request.data)
    assert body["contents"][0]["parts"][0]["text"] == "## Transcript:\n일단계. 썰어요."
    assert body["generationConfig"]["temperature"] == 1.75
    assert request.full_url.endswith("/models/gemini-3.8-flash-tts:generateContent")
    voice = body["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]
    assert voice == {"voiceName": "Erinome"}
    assert list(voice_env.glob("*.wav"))


def test_wav_from_the_service_is_kept_as_is(voice_env, monkeypatch):
    wav = b"RIFF\x00\x00\x00\x00WAVEfmt rest"
    monkeypatch.setattr(
        recipe_tts.urllib.request,
        "urlopen",
        lambda request, timeout: _response(
            [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}}]
        ),
    )
    assert recipe_tts.step_voice("일단계. 썰어요.") == wav


def test_missing_key_or_switch_off_never_calls_the_service(voice_env, monkeypatch):
    monkeypatch.setattr(recipe_tts.urllib.request, "urlopen", pytest.fail)
    for switch in ("off", ""):
        monkeypatch.setenv("ONEEAT_RECIPE_TTS", switch)
        with pytest.raises(RecipeVoiceUnavailable):
            recipe_tts.step_voice("일단계. 썰어요.")
    monkeypatch.setenv("ONEEAT_RECIPE_TTS", "on")
    key_file = voice_env / "secrets" / "gemini_api_key"
    # No key file setting, a missing file, an empty file, or an OpenAI key: never call Google.
    for setup in ("unset", "missing", "empty", "openai"):
        if setup == "unset":
            monkeypatch.delenv("ONEEAT_RECIPE_TTS_KEY_FILE")
        else:
            monkeypatch.setenv("ONEEAT_RECIPE_TTS_KEY_FILE", str(key_file))
            if setup == "missing":
                key_file.unlink(missing_ok=True)
            else:
                key_file.write_text("" if setup == "empty" else "sk-test", encoding="utf-8")
        with pytest.raises(RecipeVoiceUnavailable):
            recipe_tts.step_voice("일단계. 썰어요.")


def test_service_errors_become_unavailable_without_the_key_in_logs(voice_env, monkeypatch, caplog):
    def refused(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(recipe_tts.urllib.request, "urlopen", refused)
    with pytest.raises(RecipeVoiceUnavailable):
        recipe_tts.step_voice("일단계. 썰어요.")
    no_audio = lambda request, timeout: _response([{"text": "no"}])  # noqa: E731
    monkeypatch.setattr(recipe_tts.urllib.request, "urlopen", no_audio)
    with pytest.raises(RecipeVoiceUnavailable):
        recipe_tts.step_voice("일단계. 썰어요.")
    assert "test-key" not in caplog.text
    assert not list(voice_env.glob("*.wav"))


def test_tag_changes_with_voice_and_model(voice_env, monkeypatch):
    before = recipe_tts.voice_tag("일단계. 썰어요.")
    monkeypatch.setenv("ONEEAT_RECIPE_TTS_VOICE", "Other")
    assert recipe_tts.voice_tag("일단계. 썰어요.") != before


def test_cut_off_response_is_unavailable_not_a_server_error(voice_env, monkeypatch):
    class CutOff(io.BytesIO):
        def read(self, *args):
            raise http.client.IncompleteRead(b"{")

    monkeypatch.setattr(recipe_tts.urllib.request, "urlopen", lambda request, timeout: CutOff())
    with pytest.raises(RecipeVoiceUnavailable):
        recipe_tts.step_voice("일단계. 썰어요.")


def test_first_requests_at_the_same_time_keep_one_whole_file(voice_env, monkeypatch):
    pcm = b"\x07\x00" * 50_000
    both_calling = threading.Barrier(2)

    def slow_urlopen(request, timeout):
        both_calling.wait(timeout=5)
        data = base64.b64encode(pcm).decode()
        return _response([{"inlineData": {"mimeType": "audio/L16;rate=24000", "data": data}}])

    monkeypatch.setattr(recipe_tts.urllib.request, "urlopen", slow_urlopen)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(recipe_tts.step_voice("일단계. 썰어요.")))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    saved = list(voice_env.glob("*.wav"))
    assert len(saved) == 1
    assert saved[0].read_bytes() == results[0] == results[1]
    assert saved[0].read_bytes().endswith(pcm)
    assert not list(voice_env.glob("*.part"))
