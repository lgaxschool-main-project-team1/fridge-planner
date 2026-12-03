"""Transcribe a checked schedule photo into the R1 contract."""

from base64 import b64encode
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from app.tools.errors import VisionUnavailable
from app.tools.meal_plan_vision import MealPlanVisionResult
from app.tools.vision_response import response_text

PROMPT_PATH = Path(__file__).with_name("meal_plan_vision_prompt.md")
PROMPT = PROMPT_PATH.read_text(encoding="utf-8").strip()


def schedule_vision_payload(
    image: bytes, *, model: str, image_format: Literal["png", "jpeg"] = "jpeg"
) -> dict:
    return {
        "model": model,
        "store": False,
        "reasoning": {"effort": "medium"},
        "max_output_tokens": 20000,
        "instructions": PROMPT,
        "input": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_image",
                        "image_url": f"data:image/{image_format};base64,"
                        + b64encode(image).decode("ascii"),
                        "detail": "high",
                    }
                ],
            }
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "meal_plan_vision",
                "strict": True,
                "schema": MealPlanVisionResult.model_json_schema(),
            }
        },
    }


def recognize_schedule(
    jpeg: bytes, *, model: str, api_key: str, can_send: Callable[[], bool]
) -> dict:
    payload = schedule_vision_payload(jpeg, model=model)
    for _ in range(2):
        if not can_send():
            raise VisionUnavailable("Schedule photo or consent is no longer available")
        try:
            raw = response_text(payload, api_key, timeout=180, max_bytes=1024 * 1024)
            return MealPlanVisionResult.model_validate_json(raw).model_dump()
        except ValueError:
            continue
    raise VisionUnavailable("Schedule Vision output failed validation")
