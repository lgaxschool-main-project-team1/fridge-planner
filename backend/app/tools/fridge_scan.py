"""List the ingredients visible in one fridge photo for parent stock registration.

Unlike ``fridge_vision`` (A5: is each requested ingredient present?), this reads
the names of what is visible so the parent can pick which ones to register.
Presence only: no quantity, freshness or expiry (CLAUDE.md photo rules).
The result is a suggestion list; nothing is stored until the parent confirms.
"""

import json
import logging
from base64 import b64encode
from collections.abc import Callable
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.tools.errors import InvalidVisionResponse, VisionUnavailable
from app.tools.vision_response import response_text as _response_text

MAX_ITEMS = 30
_PROMPT = Path(__file__).with_name("fridge_scan_prompt.md").read_text(encoding="utf-8").strip()
logger = logging.getLogger(__name__)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Item(_StrictModel):
    name: str = Field(min_length=1, max_length=40)
    status: Literal["confirmed", "uncertain"]


class _ScanResult(_StrictModel):
    photo_id: str
    photo_quality: Literal["ok", "unreadable"]
    items: list[_Item] = Field(max_length=MAX_ITEMS)


def _validate_response(raw: str, photo_id: str) -> dict:
    result = _ScanResult.model_validate_json(raw)
    if result.photo_id != photo_id:
        raise ValueError("Vision photo does not match the request")
    if result.photo_quality == "unreadable":
        return {"photo_quality": "unreadable", "items": []}
    items: dict[str, dict] = {}
    for row in result.items:
        name = " ".join(row.name.split())
        if not name:
            raise ValueError("Empty ingredient name")
        previous = items.get(name)
        # The same name twice keeps the stronger reading.
        if previous is None or (previous["status"] == "uncertain" and row.status == "confirmed"):
            items[name] = {"name": name, "status": row.status}
    return {"photo_quality": "ok", "items": list(items.values())}


def list_fridge_ingredients(
    jpeg: bytes,
    *,
    model: str,
    api_key: str,
    can_send: Callable[[], bool],
) -> dict:
    """One provider request (one retry only when the output fails validation)."""
    photo_id = str(uuid4())
    image_url = "data:image/jpeg;base64," + b64encode(jpeg).decode("ascii")
    payload = {
        "model": model,
        "store": False,
        "reasoning": {"effort": "medium"},
        "max_output_tokens": 4096,
        "instructions": _PROMPT,
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": json.dumps({"photo_id": photo_id})},
                    {"type": "input_image", "image_url": image_url, "detail": "high"},
                ],
            }
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "fridge_scan",
                "strict": True,
                "schema": _ScanResult.model_json_schema(),
            }
        },
    }
    for _ in range(2):
        if not can_send():
            raise VisionUnavailable("Fridge photo or consent is no longer available")
        try:
            return _validate_response(_response_text(payload, api_key), photo_id)
        except ValueError:
            continue
    logger.warning("Fridge scan Vision output failed validation twice")
    raise InvalidVisionResponse("Fridge scan Vision output failed validation")
