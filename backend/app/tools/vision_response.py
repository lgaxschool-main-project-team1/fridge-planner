"""Read one bounded structured result from the Vision provider."""

import json
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from app.tools.errors import VisionUnavailable

_RESPONSE_BYTES = 128 * 1024


def read_vision_key(path: str) -> str:
    if not path.strip():
        return ""
    try:
        return Path(path.strip()).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def response_text(payload: dict, api_key: str) -> str:
    try:
        with closing(HTTPSConnection("api.openai.com", timeout=25)) as connection:
            connection.request(
                "POST",
                "/v1/responses",
                body=json.dumps(payload, ensure_ascii=False).encode(),
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            )
            with connection.getresponse() as response:
                if response.status != 200:
                    raise VisionUnavailable("Vision provider request failed")
                data = response.read(_RESPONSE_BYTES + 1)
    except (OSError, HTTPException):
        raise VisionUnavailable("Vision provider connection failed") from None
    if len(data) > _RESPONSE_BYTES:
        raise ValueError("Vision response exceeded size limit")
    body = json.loads(data)
    if not isinstance(body, dict) or body.get("status") != "completed":
        raise ValueError("Vision response did not complete")
    output = body.get("output")
    if not isinstance(output, list):
        raise ValueError("Vision response has no output")
    content = [
        part
        for item in output
        if isinstance(item, dict)
        and item.get("type") == "message"
        and isinstance(item.get("content"), list)
        for part in item["content"]
        if isinstance(part, dict)
    ]
    if any(part.get("type") == "refusal" for part in content):
        raise VisionUnavailable("Vision provider refused this photo")
    texts = [part.get("text") for part in content if part.get("type") == "output_text"]
    if len(texts) != 1 or not isinstance(texts[0], str):
        raise ValueError("Vision response has no single structured result")
    return texts[0]
