"""Read one reviewed recipe step aloud with Gemini TTS and keep each sentence once on disk.

The sentence is built here from the reviewed steps, in the same order as the app's
RecipeGuide.fromJson, so a client can never send its own text to the speech model.
The API key is read from a server-only key file (Docker secret) and is never logged.
"""

import base64
import hashlib
import http.client
import json
import logging
import os
import re
import struct
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

# R4 voice choice (12/18): Erinome on the full TTS model, tried in AI Studio.
DEFAULT_MODEL = "gemini-3.8-flash-tts"
DEFAULT_VOICE = "Erinome"
TEMPERATURE = 1.75
_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_TIMEOUT_SECONDS = 30
_MAX_SENTENCE = 600
_ONES = ("", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구")
_STEP_NUMBER = re.compile(r"(\d+)\s*단계")


class RecipeVoiceUnavailable(Exception):
    """No key, switched off, or the speech service failed: the app reads with the device voice."""


def sino_number(n: int) -> str:
    """1 → 일, 11 → 십일, 20 → 이십 (1~99), same as the app's sinoNumber."""
    if n <= 0 or n >= 100:
        return str(n)
    tens, ones = divmod(n, 10)
    head = "" if tens == 0 else ("" if tens == 1 else _ONES[tens]) + "십"
    return head + _ONES[ones]


_MEASURE = re.compile(
    r"(?<![\d./])(\d+½?|½|¼|¾|[123]/[234])\s*(큰술|작은술|개|알|모|쪽|마리|장|공기|대|줄기)"
    r"(?!월|인분|분|시|간|입|당량)"
)


def _say_measure(match: re.Match) -> str:
    number, unit = match.groups()
    parts = {
        "½": "반",
        "1/2": "반",
        "2/4": "반",
        "¼": "사분의 일",
        "1/4": "사분의 일",
        "¾": "사분의 삼",
        "3/4": "사분의 삼",
        "1/3": "삼분의 일",
        "2/3": "삼분의 이",
    }
    if number in parts:
        return f"{parts[number]} {unit}"
    words = ("한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열")
    digits = number.removesuffix("½")
    if digits not in {str(n) for n in range(1, 11)}:
        return match.group()
    return f"{words[int(digits) - 1]} {unit}" + (" 반" if number.endswith("½") else "")


def spoken_text(text: str) -> str:
    text = _MEASURE.sub(_say_measure, text)
    return _STEP_NUMBER.sub(lambda m: f"{sino_number(int(m[1]))}단계", text)


def _ordered(raw) -> list[tuple[int, str]] | None:
    if raw is None:
        return []
    if not isinstance(raw, list):
        return None
    steps, seen = [], set()
    for entry in raw:
        if not isinstance(entry, dict):
            return None
        no, text = entry.get("no"), entry.get("text")
        if type(no) is not int or no in seen or not isinstance(text, str) or not text.strip():
            return None
        seen.add(no)
        cues = entry.get("cues")
        if isinstance(cues, list):
            text = "\n".join(
                [text, *(cue.strip() for cue in cues if isinstance(cue, str) and cue.strip())]
            )
        steps.append((no, text))
    return sorted(steps)


def recipe_step_sentences(steps) -> list[str]:
    """Spoken sentences ('일단계. …') in the app's step order; [] when the data is not usable."""
    if not isinstance(steps, dict):
        return []
    # The beginner guide is what the app shows, so read the same sentences aloud.
    guide = steps.get("guide")
    texts = (
        guide["steps"]
        if isinstance(guide, dict) and isinstance(guide.get("steps"), dict)
        else steps
    )
    common, adult, child = (_ordered(texts.get(key)) for key in ("common", "adult", "child"))
    if common is None or adult is None or child is None:
        return []
    split = steps.get("split")
    after = split.get("after_step") if isinstance(split, dict) else None
    instruction = split.get("instruction") if isinstance(split, dict) else None
    if split is not None and (
        not isinstance(instruction, str)
        or not instruction.strip()
        or not any(no == after for no, _ in common)
    ):
        return []

    lines: list[str] = []
    for no, text in common:
        lines.append(text)
        if no == after:
            lines.append(f"아이 몫 나누기. {instruction}")
    lines += [f"어른 몫. {text}" for _, text in adult]
    lines += [f"아이 몫. {text}" for _, text in child]
    return [spoken_text(f"{i}단계. {line}") for i, line in enumerate(lines, start=1)]


def voice_settings() -> tuple[str, str]:
    model = os.environ.get("ONEEAT_RECIPE_TTS_MODEL", "").strip() or DEFAULT_MODEL
    voice = os.environ.get("ONEEAT_RECIPE_TTS_VOICE", "").strip() or DEFAULT_VOICE
    return model, voice


def voice_tag(sentence: str) -> str:
    """Cache name and ETag: the same model, voice and sentence give the same audio."""
    model, voice = voice_settings()
    return hashlib.sha256(f"{model}\n{voice}\n{sentence}".encode()).hexdigest()


def _cache_dir() -> Path:
    configured = os.environ.get("ONEEAT_RECIPE_TTS_CACHE_DIR", "").strip()
    return Path(configured) if configured else Path(tempfile.gettempdir()) / "oneeat-recipe-voice"


def _api_key() -> str:
    # Off unless the server says on (same rule as ONEEAT_STOCK_SCAN): an external call.
    if os.environ.get("ONEEAT_RECIPE_TTS", "").strip().lower() != "on":
        raise RecipeVoiceUnavailable("recipe voice is switched off")
    # Same Gemini key file as fridge video analysis (#430), mounted as a Docker secret.
    path = os.environ.get("ONEEAT_RECIPE_TTS_KEY_FILE", "").strip()
    if not path:
        raise RecipeVoiceUnavailable("ONEEAT_RECIPE_TTS_KEY_FILE is not set")
    try:
        key = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        raise RecipeVoiceUnavailable("speech key file is unreadable") from None
    if not key:
        raise RecipeVoiceUnavailable("speech key file is empty")
    # An OpenAI-style key must never be sent to Google.
    if key.startswith("sk-"):
        raise RecipeVoiceUnavailable("speech key is not a Gemini key")
    return key


def _wav(pcm: bytes, mime_type: str) -> bytes:
    """Wrap raw 16-bit PCM (audio/L16;rate=24000) in a WAV header."""
    rate = 24000
    for part in mime_type.split(";")[1:]:
        name, _, value = part.strip().partition("=")
        if name == "rate" and value.isdigit():
            rate = int(value)
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    return header + b"data" + struct.pack("<I", len(pcm)) + pcm


def _synthesize(sentence: str, key: str) -> bytes:
    model, voice = voice_settings()
    body = {
        "contents": [{"role": "user", "parts": [{"text": f"## Transcript:\n{sentence}"}]}],
        "generationConfig": {
            "temperature": TEMPERATURE,
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    request = urllib.request.Request(
        _ENDPOINT.format(model=model),
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as error:
        logger.warning("Recipe voice request failed with HTTP %s", error.code)
        raise RecipeVoiceUnavailable("speech service refused") from None
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError):
        logger.warning("Recipe voice request failed")
        raise RecipeVoiceUnavailable("speech service unreachable") from None

    for candidate in payload.get("candidates") or []:
        for part in (candidate.get("content") or {}).get("parts") or []:
            inline = part.get("inlineData") or {}
            if not inline.get("data"):
                continue
            try:
                audio = base64.b64decode(inline["data"], validate=True)
            except ValueError:
                break
            mime_type = str(inline.get("mimeType") or "")
            if audio.startswith(b"RIFF") and audio[8:12] == b"WAVE":
                return audio
            if mime_type.startswith("audio/L16") or mime_type.startswith("audio/pcm"):
                return _wav(audio, mime_type)
    logger.warning("Recipe voice response had no usable audio")
    raise RecipeVoiceUnavailable("no audio in the response")


def step_voice(sentence: str) -> bytes:
    """WAV for one sentence: from the cache when made before, otherwise made once and saved."""
    if not sentence or len(sentence) > _MAX_SENTENCE:
        raise RecipeVoiceUnavailable("sentence out of range")
    path = _cache_dir() / f"{voice_tag(sentence)}.wav"
    try:
        return path.read_bytes()
    except OSError:
        pass

    audio = _synthesize(sentence, _api_key())
    part = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # A unique name per request: API threads share one process, so a pid name could collide.
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f"{path.stem}.", suffix=".part", delete=False
        ) as file:
            part = Path(file.name)
            file.write(audio)
        os.replace(part, path)
    except OSError:
        logger.warning("Recipe voice cache could not be written")
        if part is not None:
            part.unlink(missing_ok=True)
    return audio
