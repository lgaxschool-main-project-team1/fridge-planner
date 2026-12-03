"""Call Vision and validate the fridge output before handing it to the graph."""

import json
import logging
from base64 import b64encode
from collections.abc import Callable
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.tools.errors import VisionUnavailable

_RESPONSE_BYTES = 128 * 1024
_REASONS = {
    "confirmed": {"label_readable", "appearance_distinct"},
    "uncertain": {"partially_occluded", "region_unclear", "label_unreadable", "ambiguous_item"},
    "not_seen": {"no_visible_evidence"},
}
# R1's Korean prompt used by the F01 development smoke (PR #190, 5f2b76d).
_PROMPT = Path(__file__).with_name("fridge_vision_prompt.md").read_text(encoding="utf-8").strip()
logger = logging.getLogger(__name__)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Location(_StrictModel):
    fridge_zone: (
        Literal[
            "upper_shelf", "middle_shelf", "lower_shelf", "produce_drawer", "door_shelf", "freezer"
        ]
        | None
    )
    frame_region: (
        Literal["upper_left", "upper_right", "lower_left", "lower_right", "full_frame"] | None
    )


class _PhotoIssue(_Location):
    type: Literal["cropped", "blur", "dark", "occluded"]


class _Ingredient(_StrictModel):
    ingredient_id: str
    status: Literal["confirmed", "uncertain", "not_seen"]
    reason: Literal[
        "label_readable",
        "appearance_distinct",
        "partially_occluded",
        "region_unclear",
        "label_unreadable",
        "ambiguous_item",
        "no_visible_evidence",
    ]
    evidence: str = Field(max_length=80)
    retake_hint: _Location


class _FridgeResult(_StrictModel):
    photo_id: str
    photo_quality: Literal["ok", "unreadable"]
    photo_issues: list[_PhotoIssue]
    ingredient_results: list[_Ingredient]


def _validate_response(raw: str, photo_id: str, required_ids: set[str]) -> dict:
    result = _FridgeResult.model_validate_json(raw)
    if result.photo_id != photo_id:
        raise ValueError("Vision photo does not match the request")
    ids = [row.ingredient_id for row in result.ingredient_results]
    expected = required_ids if result.photo_quality == "ok" else set()
    if len(ids) != len(expected) or set(ids) != expected:
        raise ValueError("Vision ingredient results do not match the request")
    for row in result.ingredient_results:
        if row.reason not in _REASONS[row.status]:
            raise ValueError("Invalid Vision ingredient result")
        if row.status == "not_seen" and any(row.retake_hint.model_dump().values()):
            raise ValueError("Location provided without visual evidence")
    # Keep free-text evidence out of persisted graph state and public snapshots.
    return result.model_dump(exclude={"ingredient_results": {"__all__": {"evidence"}}})


def _response_text(payload: dict, api_key: str) -> str:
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


def recognize_fridge(
    jpeg: bytes,
    required: list[dict],
    *,
    model: str,
    api_key: str,
    can_send: Callable[[], bool],
) -> dict:
    ingredients = [{"ingredient_id": row["ingredient_id"], "name": row["name"]} for row in required]
    required_ids = {row["ingredient_id"] for row in ingredients}
    if not 1 <= len(ingredients) <= 6 or len(ingredients) != len(required_ids):
        raise VisionUnavailable("Invalid requested fridge ingredients")
    # This identifier is scoped to the request sent to the provider.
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
                    {
                        "type": "input_text",
                        "text": json.dumps(
                            {"photo_id": photo_id, "required_ingredients": ingredients},
                            ensure_ascii=False,
                        ),
                    },
                    {"type": "input_image", "image_url": image_url, "detail": "high"},
                ],
            }
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "fridge_vision",
                "strict": True,
                "schema": _FridgeResult.model_json_schema(),
            }
        },
    }
    for _ in range(2):
        if not can_send():
            raise VisionUnavailable("Fridge photo or consent is no longer available")
        try:
            return _validate_response(_response_text(payload, api_key), photo_id, required_ids)
        except ValueError:
            continue
    logger.warning("Fridge Vision output failed validation twice")
    raise VisionUnavailable("Fridge Vision output failed validation")
