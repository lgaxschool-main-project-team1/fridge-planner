"""Read visible text on a package for the offline video experiment."""

from base64 import b64encode
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tools.vision_response import response_text


class PrintedDate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    kind: Literal["use_by", "sell_by", "best_before", "manufactured"] | None
    printed_text: str = Field(min_length=1, max_length=64)


class PackageLabel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    product_name: str | None = Field(min_length=1, max_length=100)
    declared_weight_text: str | None = Field(min_length=1, max_length=64)
    dates: list[PrintedDate] = Field(max_length=6)

    @model_validator(mode="after")
    def require_visible_text(self):
        if self.product_name is None and self.declared_weight_text is None and not self.dates:
            raise ValueError("A readable package label must contain visible text")
        return self


class PackageLabelFrame(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    package_label: PackageLabel | None


def read_package_label(jpeg: bytes, *, model: str, api_key: str) -> PackageLabelFrame:
    payload = {
        "model": model,
        "store": False,
        "max_output_tokens": 4096,
        "instructions": (
            "영상 프레임에서 한 포장의 인쇄된 라벨을 그대로 읽으세요. "
            "포장이 여러 개이고 글자가 어느 포장에 속하는지 모호하거나 읽을 수 없으면 "
            "package_label을 null로 반환하세요. 서로 다른 포장의 정보를 합치지 마세요. "
            "상품명과 표시 중량은 확실히 읽을 수 있는 부분만 입력하세요. "
            "중량은 숫자와 질량 단위가 모두 보일 때 원문 그대로 반환하세요. "
            "남은 양, 개수, 부피는 중량으로 바꾸지 마세요. "
            "날짜 원문은 읽히는 경우에만 반환하고, 연월일을 보완하거나 변환하지 마세요. "
            "소비기한(use_by), 유통기한(sell_by), 품질유지기한(best_before), "
            "제조일(manufactured)은 해당 표기가 읽힐 때만 구분하세요. "
            "읽을 수 있는 날짜에 항목명이 없으면 kind는 null입니다. "
            "기한이 지났는지, 신선도나 먹어도 되는지는 판단하지 마세요."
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
                "name": "package_label_frame",
                "strict": True,
                "schema": PackageLabelFrame.model_json_schema(),
            }
        },
    }
    return PackageLabelFrame.model_validate_json(response_text(payload, api_key))


def summarize_single_package(frames: list[dict], package_name: str) -> dict:
    """Combine observations of an operator-selected single package, preserving evidence."""
    expected = " ".join(package_name.casefold().split())
    matching = []
    for frame in frames:
        label = frame.get("package_label")
        if not label or not label["product_name"]:
            continue
        name = " ".join(label["product_name"].casefold().split())
        if name == expected or (len(name.split()) >= 2 and expected.endswith(" " + name)):
            matching.append((frame["time_seconds"], label))

    weights = defaultdict(dict)
    dates = defaultdict(lambda: defaultdict(dict))
    for timestamp, label in matching:
        if label["declared_weight_text"]:
            text = label["declared_weight_text"]
            spellings = weights["".join(text.split())]
            spellings.setdefault(timestamp, text)
        for date in label["dates"]:
            if date["kind"] is not None:
                text = date["printed_text"]
                spellings = dates[date["kind"]]["".join(text.split())]
                spellings.setdefault(timestamp, text)

    weight = None
    if len(weights) == 1:
        spellings = next(iter(weights.values()))
        weight = {
            "printed_text": next(iter(spellings.values())),
            "supporting_frame_times": list(spellings),
        }

    confirmed_dates = []
    conflicting_dates = []
    for kind, values in dates.items():
        if len(values) != 1:
            conflicting_dates.append(kind)
            continue
        spellings = next(iter(values.values()))
        confirmed_dates.append(
            {
                "kind": kind,
                "printed_text": next(iter(spellings.values())),
                "supporting_frame_times": list(spellings),
            }
        )

    return {
        "product_name": package_name if matching else None,
        "matching_frame_times": [timestamp for timestamp, _ in matching],
        "declared_weight": weight,
        "dates": confirmed_dates,
        "weight_conflict": len(weights) > 1,
        "conflicting_date_kinds": conflicting_dates,
        "needs_parent_confirmation": True,
    }
