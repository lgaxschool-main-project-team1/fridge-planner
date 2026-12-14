"""Call Vision and validate the fridge output before handing it to the graph."""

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

_REASONS = {
    "confirmed": {"label_readable", "appearance_distinct"},
    "uncertain": {"partially_occluded", "region_unclear", "label_unreadable", "ambiguous_item"},
    "not_seen": {"no_visible_evidence"},
}
# F02 reproduced a false cheese confirmation from the shape of a wrapped block.
# Use the canonical ingredient names (plus the F02 fixture ID), not model evidence.
_PARENT_CHECK_NAMES = frozenset({"치즈", "슬라이스치즈", "치즈슬라이스"})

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
    parent_check_ids = {
        item["ingredient_id"]
        for item in ingredients
        if item["ingredient_id"] == "cheese" or "".join(item["name"].split()) in _PARENT_CHECK_NAMES
    }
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
            result = _validate_response(_response_text(payload, api_key), photo_id, required_ids)
            for row in result["ingredient_results"]:
                if row["ingredient_id"] not in parent_check_ids:
                    continue
                if row["status"] == "confirmed":
                    row["status"] = "uncertain"
                    row["reason"] = "ambiguous_item"
                # For these targets, use a parent answer rather than a targeted retake.
                row["retake_hint"] = {"fridge_zone": None, "frame_region": None}
            return result
        except ValueError:
            continue
    logger.warning("Fridge Vision output failed validation twice")
    raise InvalidVisionResponse("Fridge Vision output failed validation")
