"""Validate the R1 plate output and expose only the graph's two public fields."""

import json
from base64 import b64encode
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tools.errors import VisionUnavailable
from app.tools.images.plate import CalendarCrop
from app.tools.vision_response import response_text

_PROMPT = (
    "식후 사진에서 대상 도전 채소와 접시를 확인하고 JSON 한 개를 반환한다. "
    "이번 흐름에는 부모가 확인한 처음 제공량이 없으므로 remaining_state는 indeterminate로 둔다. "
    "비교 근거 없음은 no_baseline으로 기록하고, 더 직접적인 판독 방해가 있으면 그 사유를 쓴다. "
    "접시 하나를 명확히 특정할 때만 방향 보정된 사진의 좌상단 기준 정규화 자르기 좌표를 준다. "
    "접시가 모호하거나 대상 사진이 아니면 calendar_crop은 null이다. "
    "evidence에는 보이는 사실만 짧게 쓰고, 근거가 없으면 null을 쓴다. "
    "사진으로 섭취량, 칼로리, 맛봄, 자발성, 알레르기 안전을 추론하지 않는다."
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Crop(_StrictModel):
    x: float
    y: float
    width: float
    height: float

    @model_validator(mode="after")
    def check_bounds(self):
        CalendarCrop(**self.model_dump())
        return self


class _PlateResult(_StrictModel):
    remaining_state: Literal["unchanged", "reduced", "almost_none", "indeterminate"]
    reason_code: (
        Literal[
            "not_target",
            "multiple_plates",
            "wrong_angle",
            "cropped",
            "occluded",
            "glare",
            "ambiguous_item",
            "no_baseline",
        ]
        | None
    )
    evidence: str | None = Field(max_length=80)
    calendar_crop: _Crop | None

    @model_validator(mode="after")
    def check_without_baseline(self):
        if self.remaining_state != "indeterminate" or self.reason_code is None:
            raise ValueError("Plate photos without a serving baseline require an unknown result")
        if self.reason_code in {"not_target", "multiple_plates"} and self.calendar_crop is not None:
            raise ValueError("An ambiguous plate cannot provide a calendar crop")
        return self


def recognize_plate(
    jpeg: bytes,
    vegetable: str | None,
    *,
    model: str,
    api_key: str,
    can_send: Callable[[], bool],
) -> dict:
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
                        "text": json.dumps({"challenge_vegetable": vegetable}, ensure_ascii=False),
                    },
                    {
                        "type": "input_image",
                        "image_url": "data:image/jpeg;base64," + b64encode(jpeg).decode("ascii"),
                        "detail": "high",
                    },
                ],
            }
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "plate_vision",
                "strict": True,
                "schema": _PlateResult.model_json_schema(),
            }
        },
    }
    for _ in range(2):
        if not can_send():
            raise VisionUnavailable("Plate photo or consent is no longer available")
        try:
            result = _PlateResult.model_validate_json(response_text(payload, api_key))
        except ValueError:
            continue
        return {
            "plate_state": result.remaining_state,
            "calendar_crop": result.calendar_crop.model_dump() if result.calendar_crop else None,
        }
    raise VisionUnavailable("Plate Vision output failed validation")
