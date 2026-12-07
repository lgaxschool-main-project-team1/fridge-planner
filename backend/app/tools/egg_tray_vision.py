"""Experimental count of one egg tray from quality-checked video frames."""

from base64 import b64encode
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tools.vision_response import response_text

MIN_FULL_FRAME_SEPARATION_SECONDS = 0.5


class EggTrayFrame(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    coverage: Literal["full", "partial", "not_seen", "ambiguous"]
    visible_eggs: int | None = Field(ge=0)

    @model_validator(mode="after")
    def validate_count(self):
        if (self.coverage in ("full", "partial")) != (self.visible_eggs is not None):
            raise ValueError("Only an identifiable single tray can have a visible egg count")
        return self


def inspect_egg_tray(jpeg: bytes, *, model: str, api_key: str) -> EggTrayFrame:
    payload = {
        "model": model,
        "store": False,
        "max_output_tokens": 4096,
        "instructions": (
            "냉장고 위 고정 카메라에서 촬영한 달걀판을 점검합니다. "
            "한 판의 모든 가장자리와 칸이 화면 안에 있고 손이나 물체에 가려지지 않으면 full, "
            "한 판이 보이나 가장자리나 칸이 잘리거나 가려졌으면 partial입니다. "
            "달걀판을 볼 수 없으면 not_seen, "
            "여러 판이 있거나 흐려 판단할 수 없으면 ambiguous입니다. "
            "full 또는 partial이면 행마다 구별해서 볼 수 있는 달걀만 세고 빈 칸은 제외하세요. "
            "가려지거나 화면 밖인 칸의 달걀 수와 제품의 표준 포장 용량을 추측하지 마세요. "
            "잘린 달걀은 다른 달걀과 구별되는 경우에만 세세요. "
            "not_seen 또는 ambiguous이면 visible_eggs는 null을 반환하세요."
        ),
        "input": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_image",
                        "image_url": "data:image/jpeg;base64," + b64encode(jpeg).decode("ascii"),
                        "detail": "high",
                    }
                ],
            }
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "egg_tray_frame",
                "strict": True,
                "schema": EggTrayFrame.model_json_schema(),
            }
        },
    }
    return EggTrayFrame.model_validate_json(response_text(payload, api_key))


def summarize_egg_tray(frames: list[dict]) -> dict:
    observations = [frame for frame in frames if frame.get("visible_eggs") is not None]
    minimum = max((frame["visible_eggs"] for frame in observations), default=None)
    full_times = {frame["time_seconds"] for frame in observations if frame["coverage"] == "full"}
    full_counts = {frame["visible_eggs"] for frame in observations if frame["coverage"] == "full"}
    total = None
    separated = (
        len(full_times) >= 2
        and round(max(full_times) - min(full_times), 3) >= MIN_FULL_FRAME_SEPARATION_SECONDS
    )
    if separated and full_counts == {minimum}:
        if not any(frame.get("coverage") == "ambiguous" for frame in frames):
            total = minimum
    return {
        "observed_trays": 1 if observations else None,
        "minimum_visible_eggs": minimum,
        "estimated_total_eggs": total,
        "supporting_frame_times": [
            frame["time_seconds"] for frame in observations if frame["visible_eggs"] == minimum
        ],
        "needs_parent_confirmation": True,
    }
