"""Local experiment: fridge video -> in/out events -> inventory update proposal.

Expansion-scope (재고 관리) experiment. It is not connected to the app, Worker or DB.

Pipeline (Tools compute, the model only reads the video):
1. OpenCV samples the clip at up to 24 fps (Gemini's maximum) at source resolution. Each
   frame gets the OpenCV quality step (too dark/bright: withheld; blurry: kept, because an
   item in motion is always blurred, and counted) and then the YuNet face check. A frame
   with a detected face is never sent: ``drop`` (default) withholds it. ``mask`` pixelates
   the face box for local inspection only and refuses the external call. The clip is not
   sent when too few frames remain.
2. The frames are re-encoded locally into a silent MP4 with the source time burned in.
   Audio and container metadata (e.g. GPS) never leave the machine.
3. Gemini reads the MP4 natively and returns events through a JSON schema.
4. Each event is validated. Rule violations do not discard the whole response; the event
   is moved to parent review with a reason.
5. ``apply_events`` computes a proposal. Only clear events (known item, known direction,
   counted or label-printed quantity in the stock unit, no over-removal, stock not emptied,
   whole counts up to 12, no duplicate, no printed weight on removal) are ready to apply.
   A matched removal and return contributes only its net change, with a count or scale
   reading for both movements. An uncertain return generates a single review request.
   Nothing is applied without the parent. The CLI saves the previewed reports with
   ``--save-proposal`` and ``--apply-proposal`` applies exactly those events later,
   without calling the model again. Held events stay stored per video hash.
"""

import argparse
import base64
import hashlib
import json
import logging
import os
import re
import tempfile
from collections.abc import Callable
from copy import deepcopy
from math import isfinite
from pathlib import Path
from time import perf_counter, sleep
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.tools.errors import InvalidVisionResponse, VisionUnavailable
from app.tools.images.validation import (
    FACE_IMAGE_LONG_SIDE,
    FACE_SCORE_THRESHOLD,
    MAX_MEAN_BRIGHTNESS,
    MIN_MEAN_BRIGHTNESS,
    MIN_SHARPNESS,
    QUALITY_IMAGE_LONG_SIDE,
    YUNET_MODEL,
    ImageInspectionUnavailable,
)

logger = logging.getLogger(__name__)

# Compose passes an empty string when the variable is unset (#429), so empty means default too.
DEFAULT_MODEL = os.environ.get("ONEEAT_VIDEO_MODEL", "").strip() or "gemini-3.8-flash"
DEFAULT_KEY_FILE = Path.home() / ".config" / "oneeat" / "gemini-api-key"
SAMPLE_FPS = 24  # Gemini accepts up to 24 fps; capped at the source rate
MAX_DURATION_SECONDS = 30
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_LONG_SIDE = 1280  # fallback only when the source-resolution clip is too large
MAX_INLINE_VIDEO_BYTES = 14 * 1024 * 1024  # base64 stays under the 20MB request limit
FACE_MASK_MARGIN = 0.2
MIN_SENDABLE_FRAMES = 4
MIN_SENDABLE_RATIO = 0.5
MAX_EVENTS = 20
DUPLICATE_WINDOW_SECONDS = 1.0  # same item+direction this close is one movement
MAX_AUTO_COUNT = 12  # larger counted quantities (egg trays) always go to parent review
_MAX_RESPONSE_BYTES = 256 * 1024
_RETRY_DELAYS = (5, 15)  # seconds; only for 429/500/503 (provider overload)

Unit = Literal["개", "팩", "봉", "g", "ml"]
Direction = Literal["in", "out", "uncertain"]
# drop: a frame with a detected face is withheld (team default for external calls).
# mask: only the face box is pixelated (experiment option; needs a team decision).
FacePolicy = Literal["drop", "mask"]
QuantitySource = Literal["counted", "label_printed", "scale_reading", "unknown"]
ReturnMatch = Literal["tracked_units", "same_opened_package", "visible_transfer"]

PROMPT = """너는 냉장고 앞 고정 카메라 영상에서 냉장고에 넣거나 뺀 식품을 기록한다.
영상 좌상단의 t=초 표시가 원본 영상 시각이다. 검은 BLOCKED 화면과 모자이크 처리된
작은 영역은 근거로 쓰지 않는다.

규칙:
- 이 영상에는 냉장고에 물건을 넣거나 빼는 장면만 찍혀 있다. 선반에 놓인 모습은 보이지
  않아도 된다. direction은 물건이 냉장고 안쪽으로 들어가면 in, 냉장고 안쪽에서
  나오면 out이다. 한쪽 장면만 보이거나 가려졌으면 uncertain으로 둔다.
  손에 들고 있는 것만으로 방향을 정하지 않는다.
- 물건이 카메라 화면 아래·옆으로 나가거나 화면에서 사라지는 것은 out이 아니다. out은
  물건이 냉장고 안쪽에서 나오는 장면이 있어야 한다. 영상 시작·끝에 잘려 보이는
  움직임만으로 사건을 만들지 않는다.
- 같은 물건을 한 번 옮긴 것은 사건 1개다. 같은 품목 여러 개를 한 번에 옮기면
  사건 1개에 quantity로 개수를 적는다. 달걀판에서 낱개를 꺼낼 때는 실제로 경계를 넘은
  달걀만 센다. 한 손에 든 1~2개가 모두 보이면 그 개수를 사용한다. 판의 용량이나
  빈 칸 수로 꺼낸 개수를 추정하지 않는다.
- quantity_source:
  counted = 영상에서 낱개·팩을 직접 셀 수 있음 (unit은 개·팩·봉),
  label_printed = 포장에 인쇄된 중량·용량을 영상에서 읽음 (unit은 g·ml),
  scale_reading = 그 식재료만 잰 순중량을 저울 표시에서 직접 읽음 (unit은 g). 용기 무게가
  포함됐는지 모르거나 숫자가 흐리면 unknown,
  unknown = 셀 수도 읽을 수도 없음 (quantity와 unit은 null).
  눈대중으로 g을 적지 않는다. 일부만 보이면 보이는 개수가 아니라 unknown으로 둔다.
- all_units_visible: counted일 때 옮긴 낱개·팩 전부가 한 장면 이상에서 가려짐 없이 보여
  빠짐없이 셌으면 true다. 판·상자처럼 일부가 화면 밖이나 가려져 있으면 false다.
- 앞서 꺼낸 재료가 돌아오는 장면에서도 out, in을 각각 기록한다. 돌아오는 in에만
  return_match를 적는다. 달걀 같은 온전한 낱개가 앞에서 꺼낸 것의 일부 또는 전부임을
  영상에서 추적했으면 tracked_units, 같은 개봉 포장임을 구별되는 특징으로 확인했으면
  same_opened_package다. 원래 재료에서 새 그릇으로 옮겨 담는 장면을 확인한 경우
  visible_transfer다. 품목·상품·포장 디자인이 같거나 시간상 가까운 것만으로는
  동일한 물건으로 표시하지 않는다. 같은 재료의 남은 양이 처음의 반 정도로 확인되면
  remaining_hint에 half를 적을 수 있다. 이를 그램 수로 환산하지 않는다.
- 그릇이 들어오는 방향은 보이지만 가려져 내용물을 식별할 수 없으면
  contents_unidentified=true, direction=in을 적는다. 재료명·수량·return_match는 모름으로
  남긴다. 빈 그릇을 넣는 것이 명확하거나 다른 품목이 보인 경우 이 표시를 쓰지 않는다.
- 자르거나 씻었어도 조리에 아직 쓰지 않은 재료만 추적한다. 조리 완료된 음식, 반찬,
  먹다 남은 요리는 재료로 세지 않는다. 완성된 요리임이 보이는 관측은 is_prepared_dish=true로
  표시하고, 보이지 않는 그릇 속을 짐작해서 이 표시를 쓰지 않는다.
- ingredient_id는 아래 재고 목록의 id 중 같은 품목일 때만 쓴다. 목록에 없으면
  ingredient_id를 null로 두고 new_item_name에 보이는 품목명을 한국어로 적는다.
  new_item_name은 포장 문구·사진·모양으로 알 수 있는 가장 구체적인 일반 품목명
  (예: 냉동 닭가슴살, 냉동 만두)으로 쓰고 상표명은 쓰지 않는다. 품목을 알 수 없을 때만
  '냉동식품'처럼 넓은 이름을 쓴다.
- 식품이 아니면(화장품·용기만 등) is_food=false.
- 신선도·소비기한·섭취 가능 여부는 판단하지 않는다. 사람의 외모는 묘사하지 않는다.
- evidence에는 판단 근거를 한 문장(60자 이내)으로 적는다.
- 냉장고에 넣거나 뺀 장면이 없으면 events는 빈 배열이다.
"""


class InventoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ingredient_id: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    name: str = Field(min_length=1, max_length=40)
    aliases: list[str] = Field(default_factory=list, max_length=10)
    quantity: float = Field(ge=0)
    unit: Unit


class Inventory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[InventoryItem] = Field(default_factory=list, max_length=200)
    applied_video_hashes: list[str] = Field(default_factory=list)
    # Events held for parent review, per applied video hash, so a re-run can show them again.
    pending_reviews: dict[str, list[dict]] = Field(default_factory=dict)


class VideoEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time_seconds: float
    direction: Direction
    ingredient_id: str | None
    new_item_name: str | None = Field(max_length=40)
    is_food: bool
    quantity: float | None
    unit: Unit | None
    quantity_source: QuantitySource
    all_units_visible: bool
    evidence: str = Field(max_length=200)
    return_match: ReturnMatch | None = None
    remaining_hint: Literal["half"] | None = None
    contents_unidentified: bool = False
    is_prepared_dish: bool = False


class _EventsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[VideoEvent] = Field(max_length=MAX_EVENTS)


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def event_schema(ingredient_ids: list[str]) -> dict:
    """Plain JSON schema (no $defs/title) for Gemini ``responseJsonSchema``."""
    id_schema = (
        _nullable({"type": "string", "enum": ingredient_ids})
        if ingredient_ids
        else {"type": "null"}
    )
    event = {
        "type": "object",
        "properties": {
            "time_seconds": {"type": "number"},
            "direction": {"type": "string", "enum": ["in", "out", "uncertain"]},
            "ingredient_id": id_schema,
            "new_item_name": _nullable({"type": "string"}),
            "is_food": {"type": "boolean"},
            "quantity": _nullable({"type": "number"}),
            "unit": _nullable({"type": "string", "enum": ["개", "팩", "봉", "g", "ml"]}),
            "quantity_source": {
                "type": "string",
                "enum": ["counted", "label_printed", "scale_reading", "unknown"],
            },
            "all_units_visible": {"type": "boolean"},
            "evidence": {"type": "string"},
            "return_match": _nullable(
                {
                    "type": "string",
                    "enum": ["tracked_units", "same_opened_package", "visible_transfer"],
                }
            ),
            "remaining_hint": _nullable({"type": "string", "enum": ["half"]}),
            "contents_unidentified": {"type": "boolean"},
            "is_prepared_dish": {"type": "boolean"},
        },
        "required": [
            "time_seconds",
            "direction",
            "ingredient_id",
            "new_item_name",
            "is_food",
            "quantity",
            "unit",
            "quantity_source",
            "all_units_visible",
            "evidence",
        ],
    }
    return {
        "type": "object",
        # No maxItems: Gemini rejects long array bounds as "too many states";
        # the local Pydantic check enforces MAX_EVENTS instead.
        "properties": {"events": {"type": "array", "items": event}},
        "required": ["events"],
    }


# ---------------------------------------------------------------------------
# 1-2. Local sampling, face masking and re-encoding
# ---------------------------------------------------------------------------

Box = tuple[int, int, int, int]
FaceDetector = Callable[[np.ndarray], list[Box]]
Sample = tuple[float, bytes | None, str]


def detect_faces(frame: np.ndarray) -> list[Box]:
    """YuNet with the shared photo threshold; boxes are in source-frame pixels."""
    if not YUNET_MODEL.is_file():
        raise ImageInspectionUnavailable("YuNet model file is missing")
    height, width = frame.shape[:2]
    scale = min(1.0, FACE_IMAGE_LONG_SIDE / max(width, height))
    size = (round(width * scale), round(height * scale))
    image = cv2.resize(frame, size, interpolation=cv2.INTER_AREA) if scale < 1.0 else frame
    detector = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", size, FACE_SCORE_THRESHOLD)
    _, faces = detector.detect(image)
    if faces is None:
        return []
    return [tuple(int(value / scale) for value in face[:4]) for face in faces]


def mask_faces(frame: np.ndarray, boxes: list[Box]) -> np.ndarray:
    """Pixelate each detected box with a margin; the rest of the frame keeps full quality."""
    masked = frame.copy()
    height, width = frame.shape[:2]
    for x, y, box_width, box_height in boxes:
        pad_x, pad_y = int(box_width * FACE_MASK_MARGIN), int(box_height * FACE_MASK_MARGIN)
        left, top = max(0, x - pad_x), max(0, y - pad_y)
        right = min(width, x + box_width + pad_x)
        bottom = min(height, y + box_height + pad_y)
        if right <= left or bottom <= top:
            continue
        region = masked[top:bottom, left:right]
        tiny = cv2.resize(region, (4, 4), interpolation=cv2.INTER_AREA)
        masked[top:bottom, left:right] = cv2.resize(
            tiny, (right - left, bottom - top), interpolation=cv2.INTER_NEAREST
        )
    return masked


def _encode_jpeg(frame: np.ndarray) -> bytes:
    return cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()


def sample_video(
    path: Path,
    *,
    fps: int = SAMPLE_FPS,
    detector: FaceDetector = detect_faces,
    face_policy: FacePolicy = "drop",
) -> tuple[list[Sample], float, float]:
    """Return ``[(time, jpeg or None, status)]``, duration and the effective send rate.

    Frames keep their source resolution. ``drop`` withholds a frame with a detected face
    (``FACE_DETECTED``). ``mask`` (local only) pixelates the face box (``FACE_MASKED``) or
    withholds the frame if a face is still found (``FACE_BLOCKED``). Detector failure
    withholds the frame. The burned-in time is the sample target time, not the exact
    source frame time, so variable-rate video can be off by up to half a source frame.
    """
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Video exceeds 50 MiB")
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("Video could not be opened")
        source_fps = capture.get(cv2.CAP_PROP_FPS)
        count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        if not isfinite(source_fps) or source_fps <= 0 or not isfinite(count) or count < 1:
            raise ValueError("Video frame rate or length is unavailable")
        duration = count / source_fps
        if duration > MAX_DURATION_SECONDS:
            raise ValueError("Video exceeds 30 seconds")
        rate = min(float(fps), source_fps)
        # Read sequentially and keep the frame nearest to each sample time. This avoids
        # CAP_PROP_POS_FRAMES seeking, which is approximate for variable-rate phone video.
        targets = [index / rate for index in range(int(duration * rate) + 1)]
        samples: list[Sample] = []
        frame_index = 0
        target = 0
        while target < len(targets):
            ok, frame = capture.read()
            if not ok:
                break
            msec = capture.get(cv2.CAP_PROP_POS_MSEC)
            time = msec / 1000 if msec and isfinite(msec) else frame_index / source_fps
            frame_index += 1
            if time + 0.5 / source_fps < targets[target]:
                continue
            samples.append((round(targets[target], 3), *_screen(frame, detector, face_policy)))
            target += 1
    finally:
        capture.release()
    return samples, duration, rate


def _quality(frame: np.ndarray) -> str:
    """OpenCV quality step with the photo thresholds: 'ok', 'IMAGE_LIGHTING' or 'IMAGE_BLURRY'."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    scale = min(1.0, QUALITY_IMAGE_LONG_SIDE / max(width, height))
    if scale < 1.0:
        size = (round(width * scale), round(height * scale))
        gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    brightness = float(gray.mean())
    if not MIN_MEAN_BRIGHTNESS <= brightness <= MAX_MEAN_BRIGHTNESS:
        return "IMAGE_LIGHTING"
    if float(cv2.Laplacian(gray, cv2.CV_64F).var()) < MIN_SHARPNESS:
        return "IMAGE_BLURRY"
    return "ok"


def _screen(
    frame: np.ndarray, detector: FaceDetector, face_policy: FacePolicy
) -> tuple[bytes | None, str]:
    """Quality first, then faces. Only face-free 'ok' and 'IMAGE_BLURRY' frames are sent.

    Motion blur is expected while an item moves, so blurry frames are still sent (after the
    face check) and counted in the report. Too dark or too bright frames are withheld.
    """
    try:
        quality = _quality(frame)
        if quality == "IMAGE_LIGHTING":
            return None, quality
        boxes = detector(frame)
        if not boxes:
            return _encode_jpeg(frame), quality
        if face_policy == "drop":
            # Team rule (fixed-camera design doc): a face frame is not sent at all.
            return None, "FACE_DETECTED"
        masked = mask_faces(frame, boxes)
        if detector(masked):
            return None, "FACE_BLOCKED"
        return _encode_jpeg(masked), "FACE_MASKED"
    except (ImageInspectionUnavailable, cv2.error):
        return None, "INSPECTION_UNAVAILABLE"


def encode_clip(samples: list[Sample], fps: float, *, long_side: int | None = None) -> bytes:
    """Write a silent MP4 at ``fps`` with burned-in source time; withheld frames are black.

    Source resolution is kept unless ``long_side`` is given. If the result is too large to
    send inline, it is encoded again at MAX_LONG_SIDE.
    """
    first = next((jpeg for _, jpeg, _ in samples if jpeg is not None), None)
    if first is None:
        raise ValueError("No sendable frames")
    height, width = cv2.imdecode(np.frombuffer(first, np.uint8), cv2.IMREAD_COLOR).shape[:2]
    scale = min(1.0, long_side / max(width, height)) if long_side else 1.0
    size = (round(width * scale) // 2 * 2, round(height * scale) // 2 * 2)
    font = max(0.9, size[0] / 1400)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "clip.mp4"
        for codec in ("avc1", "mp4v"):
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*codec), fps, size)
            if writer.isOpened():
                break
            writer.release()
        else:
            raise VisionUnavailable("No local MP4 encoder is available")
        try:
            for time, jpeg, _ in samples:
                if jpeg is None:
                    canvas = np.zeros((size[1], size[0], 3), dtype=np.uint8)
                    cv2.putText(
                        canvas,
                        "BLOCKED",
                        (20, size[1] // 2),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        font * 1.3,
                        (255, 255, 255),
                        2,
                    )
                else:
                    canvas = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                    if canvas.shape[1::-1] != size:
                        canvas = cv2.resize(canvas, size, interpolation=cv2.INTER_AREA)
                cv2.rectangle(canvas, (0, 0), (int(190 * font), int(44 * font)), (0, 0, 0), -1)
                cv2.putText(
                    canvas,
                    f"t={time:.2f}s",
                    (8, int(32 * font)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    font,
                    (255, 255, 255),
                    2,
                )
                writer.write(canvas)
        finally:
            writer.release()
        data = path.read_bytes()
    if len(data) > MAX_INLINE_VIDEO_BYTES and long_side is None:
        return encode_clip(samples, fps, long_side=MAX_LONG_SIDE)
    if not data or len(data) > MAX_INLINE_VIDEO_BYTES:
        raise VisionUnavailable("Re-encoded clip is empty or too large to send inline")
    return data


# ---------------------------------------------------------------------------
# 3. Gemini native video call
# ---------------------------------------------------------------------------


def _gemini_json(
    payload: dict, *, model: str, api_key: str, timeout: int = 180
) -> tuple[str, dict]:
    if not re.fullmatch(r"gemini-[a-z0-9.-]+", model):
        raise ValueError("A Gemini model ID is required")
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
    )
    for attempt in range(len(_RETRY_DELAYS) + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                data = response.read(_MAX_RESPONSE_BYTES + 1)
            break
        except HTTPError as error:
            # The error body explains schema/field problems and holds no secret.
            detail = error.read(2000).decode("utf-8", "replace")
            error.close()
            logger.warning("Gemini video HTTP error status=%d body=%s", error.code, detail)
            if error.code in {429, 500, 503} and attempt < len(_RETRY_DELAYS):
                sleep(_RETRY_DELAYS[attempt])
                continue
            raise VisionUnavailable(f"Gemini video request failed ({error.code})") from None
        except (TimeoutError, URLError, OSError):
            raise VisionUnavailable("Gemini video connection failed or timed out") from None
    if len(data) > _MAX_RESPONSE_BYTES:
        raise InvalidVisionResponse("Gemini video response exceeds the limit")
    try:
        body = json.loads(data)
        (candidate,) = body["candidates"]
        if candidate["finishReason"] != "STOP":
            raise ValueError
        text = "".join(
            part["text"] for part in candidate["content"]["parts"] if not part.get("thought")
        )
        if not text:
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise InvalidVisionResponse("Gemini video response is unreadable") from None
    usage = body.get("usageMetadata") if isinstance(body.get("usageMetadata"), dict) else {}
    # Record what actually served the call: deprecated IDs can be routed to another model.
    return text, {**usage, "modelVersion": body.get("modelVersion")}


def build_payload(
    clip: bytes, inventory: Inventory, fps: float, *, recipe_used_ids: frozenset[str] = frozenset()
) -> dict:
    stock = [
        {"id": item.ingredient_id, "name": item.name, "aliases": item.aliases, "unit": item.unit}
        for item in inventory.items
    ]
    prompt = PROMPT + "\n재고 목록: " + json.dumps(stock, ensure_ascii=False)
    if recipe_used_ids:
        prompt += (
            "\n이 조리로 이미 사용량이 기록된 품목: "
            + json.dumps(sorted(recipe_used_ids), ensure_ascii=False)
            + "\n돌아온 포장이 새 포장인지 모르면 단정하지 말고, 보이는 사실만 기록한다."
        )
    return {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "inlineData": {
                            "mimeType": "video/mp4",
                            "data": base64.b64encode(clip).decode(),
                        },
                        "videoMetadata": {"fps": round(fps, 2)},
                    },
                    {"text": prompt},
                ],
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": event_schema([item.ingredient_id for item in inventory.items]),
            "mediaResolution": "MEDIA_RESOLUTION_HIGH",
            "temperature": 0,
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }


# ---------------------------------------------------------------------------
# 4. Validation
# ---------------------------------------------------------------------------


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _combine_return(out: dict, returned: dict) -> dict:
    match = returned["return_match"]
    reasons = [*out["review_reasons"], *returned["review_reasons"]]
    if match is None:
        reasons.append("return_match_unconfirmed")

    # Counts are for intact, individually tracked units. A package count and the
    # pack's printed weight give no information about the amount left after use.
    units_counted = match == "tracked_units" and all(
        row["quantity_source"] == "counted" and row["unit"] == "개" for row in (out, returned)
    )
    contents_tracked = match in {"same_opened_package", "visible_transfer"}
    amounts_weighed = contents_tracked and all(
        row["quantity_source"] == "scale_reading" and row["unit"] == "g" for row in (out, returned)
    )
    removed = out["quantity"]
    remaining = returned["quantity"]
    used = None
    if not reasons and (units_counted or amounts_weighed):
        if remaining > removed:
            reasons.append("return_exceeds_removal")
        else:
            used = round(removed - remaining, 3)
    elif match is not None:
        reasons.append("return_quantity_unconfirmed")

    hint = returned["remaining_hint"] if contents_tracked else None
    return {
        **returned,
        "direction": "out",
        "quantity": used,
        "quantity_source": returned["quantity_source"] if used is not None else "unknown",
        "unit": returned["unit"] if used is not None else None,
        "review_reasons": reasons,
        "return_observations": {"removed": out, "returned": returned},
        "remaining_hint": hint,
    }


def _combine_returns(events: list[dict]) -> list[dict]:
    grouped: dict[tuple[str | None, str], list[dict]] = {}
    for row in events:
        if row["contents_unidentified"]:
            continue
        ingredient_id = row["ingredient_id"]
        key = (ingredient_id, "" if ingredient_id else _normalize(row["new_item_name"] or ""))
        grouped.setdefault(key, []).append(row)

    observations = [row for row in events if row["contents_unidentified"]]
    for rows in grouped.values():
        if len(rows) == 2:
            out, returned = rows
            if (
                out["ingredient_id"] is not None
                and out["is_food"]
                and returned["is_food"]
                and out["direction"] == "out"
                and returned["direction"] == "in"
                and out["time_seconds"] < returned["time_seconds"]
            ):
                observations.append(_combine_return(out, returned))
                continue
        has_conflict = {"in", "out"} <= {row["direction"] for row in rows}
        for row in rows:
            if has_conflict:
                row["review_reasons"].append("conflicting_directions")
            if row["return_match"] is not None or row["remaining_hint"] is not None:
                row["review_reasons"].append("return_without_match")
            if row["quantity_source"] == "scale_reading":
                row["review_reasons"].append("scale_reading_requires_pair")
            observations.append(row)
    return sorted(observations, key=lambda row: row["time_seconds"])


def _hold_possible_container_returns(events: list[dict]) -> list[dict]:
    """An obscured incoming container can account for an earlier removal."""
    removals = [
        (index, row, row.get("return_observations", {}).get("removed", row))
        for index, row in enumerate(events)
        if row["direction"] == "out" and row["ingredient_id"] and row["is_food"]
    ]
    held = set()
    for row in events:
        if (
            not row["contents_unidentified"]
            or row["direction"] != "in"
            or "time_out_of_range" in row["review_reasons"]
            or "possible_duplicate" in row["review_reasons"]
        ):
            continue
        candidates = []
        for index, movement, removed in removals:
            if removed["time_seconds"] < row["time_seconds"]:
                held.add(index)
                candidates.append(movement)
        if candidates:
            row["possible_removals"] = list(reversed(candidates))
            row["candidate_ingredient_ids"] = list(
                dict.fromkeys(movement["ingredient_id"] for movement in reversed(candidates))
            )
    return [
        row
        for index, row in enumerate(events)
        if index not in held
        and (
            not row["contents_unidentified"]
            or row.get("possible_removals")
            or (
                "possible_duplicate" in row["review_reasons"]
                and row["direction"] == "in"
                and "time_out_of_range" not in row["review_reasons"]
                and any(removed["time_seconds"] < row["time_seconds"] for _, _, removed in removals)
            )
        )
    ]


def parse_events(
    raw: str,
    inventory: Inventory,
    duration: float,
    *,
    recipe_used_ids: frozenset[str] = frozenset(),
) -> list[dict]:
    """Validate the response shape; demote rule violations to review reasons per event."""
    try:
        parsed = _EventsResponse.model_validate_json(raw)
    except ValidationError:
        raise InvalidVisionResponse("Video events do not match the schema") from None

    by_id = {item.ingredient_id: item for item in inventory.items}
    by_name = {
        _normalize(name): item.ingredient_id
        for item in inventory.items
        for name in [item.name, *item.aliases]
    }
    events = []
    for event in sorted(parsed.events, key=lambda e: e.time_seconds):
        if event.is_prepared_dish:
            continue
        row = event.model_dump()
        reasons: list[str] = []
        if row["ingredient_id"] is None and row["new_item_name"]:
            row["ingredient_id"] = by_name.get(_normalize(row["new_item_name"]))
            if row["ingredient_id"] is not None:
                row["new_item_name"] = None
        if row["ingredient_id"] is not None and row["ingredient_id"] not in by_id:
            reasons.append("unknown_ingredient_id")
        if not 0 <= row["time_seconds"] <= duration + 0.5:
            reasons.append("time_out_of_range")
        quantity, unit, source = row["quantity"], row["unit"], row["quantity_source"]
        if quantity is not None and not isfinite(quantity):
            # NaN/Infinity would crash the integer check and cannot be written as JSON.
            reasons.append("quantity_missing_or_invalid")
            row["quantity"] = quantity = None
        if source == "unknown" and (quantity is not None or unit is not None):
            reasons.append("quantity_without_source")
        if source != "unknown" and (quantity is None or unit is None or quantity <= 0):
            if "quantity_missing_or_invalid" not in reasons:
                reasons.append("quantity_missing_or_invalid")
        if source == "counted" and unit in {"g", "ml"}:
            reasons.append("weight_not_countable")
        if source == "label_printed" and unit not in {"g", "ml", None}:
            reasons.append("label_unit_not_weight")
        if source == "scale_reading" and unit != "g":
            reasons.append("scale_unit_not_grams")
        if row["direction"] != "in" and (
            row["return_match"] is not None or row["remaining_hint"] is not None
        ):
            reasons.append("invalid_return_direction")
        if row["remaining_hint"] is not None and row["return_match"] not in {
            "same_opened_package",
            "visible_transfer",
        }:
            reasons.append("invalid_remaining_hint")
        if row["contents_unidentified"]:
            reasons.append("container_contents_unidentified")
            if row["direction"] != "in" or any(
                row[field] is not None
                for field in ("ingredient_id", "new_item_name", "quantity", "unit", "return_match")
            ):
                reasons.append("invalid_container_observation")
        if source == "counted" and not row["all_units_visible"]:
            reasons.append("partial_count")
        if source == "counted" and quantity is not None and quantity != int(quantity):
            reasons.append("non_integer_count")
        if source == "label_printed" and row["direction"] == "out":
            # A printed net weight says what the pack held, not how much was taken out.
            reasons.append("label_amount_on_removal")
        if source == "counted" and quantity is not None and quantity > MAX_AUTO_COUNT:
            # Models tend to report a tray's nominal size (30) instead of the eggs present.
            reasons.append("large_count")
        if row["ingredient_id"] in recipe_used_ids:
            # Video and the cooking receipt can describe the same use/return.
            # Keep the observation, but don't subtract or add it a second time.
            reasons.append("possible_recipe_use_or_return")
        row["review_reasons"] = reasons
        events.append(row)
    # The same item moving the same way twice within a second is one movement reported twice.
    last_seen: dict[tuple[str, str], float] = {}
    for row in events:
        key = (row["ingredient_id"] or _normalize(row["new_item_name"] or ""), row["direction"])
        previous = last_seen.get(key)
        if previous is not None and row["time_seconds"] - previous <= DUPLICATE_WINDOW_SECONDS:
            row["review_reasons"].append("possible_duplicate")
        last_seen[key] = row["time_seconds"]
    return _hold_possible_container_returns(_combine_returns(events))


# ---------------------------------------------------------------------------
# 5. Inventory proposal (Tool math, no model)
# ---------------------------------------------------------------------------


def apply_events(inventory: Inventory, events: list[dict], video_sha256: str) -> dict:
    """Return a proposal. ``ready`` events change ``proposed_inventory``; others need review."""
    if video_sha256 in inventory.applied_video_hashes:
        # Ready events were applied once; held events are shown again, never applied here.
        return {
            "status": "already_applied",
            "ready": [],
            "needs_parent_review": inventory.pending_reviews.get(video_sha256, []),
            "proposed_inventory": inventory.model_dump(),
        }
    proposed = deepcopy(inventory)
    stock = {item.ingredient_id: item for item in proposed.items}
    ready, review = [], []
    for event in events:
        reasons = list(event.get("review_reasons", []))
        item = stock.get(event["ingredient_id"]) if event["ingredient_id"] else None
        if event["direction"] == "uncertain":
            reasons.append("direction_uncertain")
        if not event["is_food"] and not event.get("contents_unidentified"):
            reasons.append("not_food")
        if item is None:
            reasons.append("new_item" if event["new_item_name"] else "item_unidentified")
        if event["quantity"] is None:
            reasons.append("quantity_unknown")
        elif item is not None and event["unit"] != item.unit:
            reasons.append("unit_mismatch")
        if not reasons and event["direction"] == "out":
            removed = event.get("return_observations", {}).get("removed", event)
            if removed["quantity"] > item.quantity:
                reasons.append("exceeds_stock")
            elif event["quantity"] == item.quantity:
                # Leaving zero is "없음"; that needs a parent tap (partial use, put back).
                reasons.append("would_empty_stock")
        entry = {**event, "review_reasons": sorted(set(reasons))}
        if entry["review_reasons"]:
            if event.get("contents_unidentified"):
                entry["review_prompt"] = "다시 넣은 그릇에 어떤 재료가 얼마나 남았나요?"
            elif "return_observations" in event:
                if "possible_recipe_use_or_return" in reasons:
                    entry["review_prompt"] = "조리 사용량은 이미 기록했어요. 남은 양이 맞나요?"
                elif event["remaining_hint"] == "half":
                    entry["review_prompt"] = "다시 넣은 재료가 반 정도 남았나요?"
                else:
                    entry["review_prompt"] = "아까 꺼낸 재료인가요? 남은 양을 확인해 주세요."
            review.append(entry)
            continue
        delta = event["quantity"] if event["direction"] == "in" else -event["quantity"]
        before = item.quantity
        item.quantity = round(before + delta, 3)
        ready.append({**entry, "stock_before": before, "stock_after": item.quantity})
    proposed.applied_video_hashes.append(video_sha256)
    if review:
        proposed.pending_reviews[video_sha256] = review
    return {
        "status": "proposal",
        "ready": ready,
        "needs_parent_review": review,
        "proposed_inventory": proposed.model_dump(),
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def analyze_video(
    path: Path,
    inventory: Inventory,
    *,
    model: str = DEFAULT_MODEL,
    api_key: str | None = None,
    fps: int = SAMPLE_FPS,
    detector: FaceDetector = detect_faces,
    face_policy: FacePolicy = "drop",
    recipe_used_ids: frozenset[str] = frozenset(),
    send: Callable[..., tuple[str, dict]] = _gemini_json,
) -> dict:
    start = perf_counter()
    if face_policy == "mask" and api_key is not None:
        # Team rule: a face-detected frame is never sent out, masked or not.
        raise ValueError("face_policy 'mask' is local only; use 'drop' for the Gemini call")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Video exceeds 50 MiB")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    video_sha256 = digest.hexdigest()
    if video_sha256 in inventory.applied_video_hashes:
        # Applied before: no second model call; show the held events again.
        return {
            "input": path.name,
            "video_sha256": video_sha256,
            "proposal": apply_events(inventory, [], video_sha256),
            "needs_parent_confirmation": True,
            "status": "already_applied",
            "elapsed_seconds": round(perf_counter() - start, 2),
        }
    samples, duration, rate = sample_video(
        path, fps=fps, detector=detector, face_policy=face_policy
    )
    statuses: dict[str, int] = {}
    for _, _, status in samples:
        statuses[status] = statuses.get(status, 0) + 1
    sendable = sum(frame is not None for _, frame, _ in samples)
    report = {
        "input": path.name,
        "scope": "확장안 로컬 실험(앱·Worker·DB 미연결)",
        "video_sha256": video_sha256,
        "duration_seconds": round(duration, 2),
        "sample_fps": round(rate, 2),
        "face_policy": face_policy,
        "frame_status_counts": statuses,
        "model": None,
        "events": [],
        "proposal": None,
        "needs_parent_confirmation": True,
    }

    def done(status: str) -> dict:
        report["status"] = status
        report["elapsed_seconds"] = round(perf_counter() - start, 2)
        return report

    if sendable < MIN_SENDABLE_FRAMES or sendable < MIN_SENDABLE_RATIO * len(samples):
        return done("insufficient_frames")
    if api_key is None:
        return done("local_checks_only")
    report["model"] = model
    try:
        clip = encode_clip(samples, rate)
        report["sent_clip_bytes"] = len(clip)
        raw, usage = send(
            build_payload(clip, inventory, rate, recipe_used_ids=recipe_used_ids),
            model=model,
            api_key=api_key,
        )
        report["model_version"] = usage.get("modelVersion")
        report["usage"] = {
            key: usage.get(key)
            for key in ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")
        }
        report["events"] = parse_events(raw, inventory, duration, recipe_used_ids=recipe_used_ids)
    except InvalidVisionResponse as error:
        report["error"] = str(error)
        return done("vision_invalid_response")
    except VisionUnavailable as error:
        report["error"] = str(error)
        return done("vision_unavailable")
    report["proposal"] = apply_events(inventory, report["events"], video_sha256)
    return done("ok")


def _read_gemini_key(path: Path) -> str:
    key = path.expanduser().read_text(encoding="utf-8").strip()
    if not key or key.startswith("sk-"):
        # An OpenAI-style key must never be sent to Google.
        raise SystemExit("key file must hold a Gemini API key")
    return key


def apply_saved_proposal(inventory: Inventory, reports: list[dict]) -> tuple[Inventory, list]:
    """Apply the events the parent previewed. The model is not called again."""
    results = []
    for report in reports:
        if report.get("status") != "ok":
            continue
        proposal = apply_events(inventory, report["events"], report["video_sha256"])
        previewed = (report.get("proposal") or {}).get("ready", [])
        if proposal["status"] == "proposal" and _ready_key(proposal["ready"]) != _ready_key(
            previewed
        ):
            # Stock changed since the preview: do not apply something the parent did not see.
            results.append({"input": report.get("input"), "status": "preview_outdated"})
            continue
        results.append({"input": report.get("input"), **proposal})
        inventory = Inventory.model_validate(proposal["proposed_inventory"])
    return inventory, results


def _ready_key(ready: list[dict]) -> list[tuple]:
    return [
        (
            e["time_seconds"],
            e["ingredient_id"],
            e["direction"],
            e["quantity"],
            e["stock_before"],
            e["stock_after"],
        )
        for e in ready
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("videos", nargs="*", type=Path)
    parser.add_argument("--inventory", type=Path, required=True, help="inventory JSON file")
    parser.add_argument("--key-file", type=Path, help=f"Gemini key file, e.g. {DEFAULT_KEY_FILE}")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--fps", type=int, default=SAMPLE_FPS, choices=range(1, 25))
    parser.add_argument(
        "--face-policy",
        choices=["drop", "mask"],
        default="drop",
        help="drop: withhold face frames (team rule); mask: local inspection only, no call",
    )
    parser.add_argument(
        "--recipe-use-receipt",
        type=Path,
        help="stock recipe-use JSON receipt for the same cooking clip",
    )
    parser.add_argument(
        "--save-proposal", type=Path, help="save the previewed reports for the parent to confirm"
    )
    parser.add_argument(
        "--apply-proposal",
        type=Path,
        help="parent confirmed: apply the saved reports' ready events to the inventory file",
    )
    args = parser.parse_args()

    inventory = Inventory.model_validate_json(args.inventory.read_text(encoding="utf-8"))
    if args.apply_proposal:
        if args.videos or args.recipe_use_receipt:
            parser.error("--apply-proposal takes only the saved preview and inventory")
        reports = json.loads(args.apply_proposal.read_text(encoding="utf-8"))
        inventory, results = apply_saved_proposal(inventory, reports)
        print(json.dumps(results, ensure_ascii=False, indent=2))
        args.inventory.write_text(
            json.dumps(inventory.model_dump(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return
    if not args.videos:
        parser.error("give videos to preview, or --apply-proposal")
    if args.face_policy == "mask" and args.key_file:
        parser.error("--face-policy mask is local only; it cannot be used with --key-file")
    api_key = _read_gemini_key(args.key_file) if args.key_file else None
    recipe_used_ids = frozenset()
    if args.recipe_use_receipt:
        if len(args.videos) != 1:
            parser.error("--recipe-use-receipt must be matched to one video")
        try:
            receipt = json.loads(args.recipe_use_receipt.read_text(encoding="utf-8"))
            recipe_used_ids = frozenset(
                row["ingredient_id"]
                for row in receipt["deductions"]
                if row["used"] > 0 and row["unit"] in ("g", "개")
            )
            if any(not isinstance(ingredient_id, str) for ingredient_id in recipe_used_ids):
                raise ValueError("invalid ingredient id")
        except (KeyError, OSError, TypeError, ValueError):
            parser.error("--recipe-use-receipt must be a recipe-use API receipt")
    reports = []
    for path in args.videos:
        try:
            report = analyze_video(
                path,
                inventory,
                model=args.model,
                api_key=api_key,
                fps=args.fps,
                face_policy=args.face_policy,
                recipe_used_ids=recipe_used_ids,
            )
        except ValueError as error:
            report = {"input": path.name, "status": "invalid_video", "error": str(error)}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        reports.append(report)
        proposal = report.get("proposal")
        if proposal and proposal["status"] == "proposal":
            # Later clips build on earlier ready changes, as one day's log would.
            inventory = Inventory.model_validate(proposal["proposed_inventory"])
    if args.save_proposal:
        args.save_proposal.write_text(
            json.dumps(reports, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
