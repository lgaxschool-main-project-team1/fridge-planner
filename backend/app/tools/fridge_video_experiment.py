"""Evaluate a local overhead video with the existing fridge Vision contract."""

import argparse
import json
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing
from math import isfinite
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
from pydantic import BaseModel

from app.tools.egg_tray_vision import inspect_egg_tray, summarize_egg_tray
from app.tools.errors import InvalidVisionResponse, VisionUnavailable
from app.tools.fridge_video_confirmation import preview_video_confirmation
from app.tools.fridge_vision import recognize_fridge
from app.tools.images.validation import ImageInspectionUnavailable, ImageRejected, inspect_image
from app.tools.package_label_vision import read_package_label, summarize_single_package

MAX_DURATION_SECONDS = 30
MAX_FILE_BYTES = 50 * 1024 * 1024
SAMPLE_COUNT = 8


MOTION_SCAN_HZ = 10
MOTION_PIXEL_THRESHOLD = 22
MOTION_AREA_RATIO = 0.025
MOTION_GAP_SECONDS = 0.4


def _uniform_indexes(last: int) -> list[int]:
    return sorted({round(last * index / (SAMPLE_COUNT - 1)) for index in range(SAMPLE_COUNT)})


def _crop_roi(frame: np.ndarray, roi: tuple[float, float, float, float] | None) -> np.ndarray:
    if roi is None:
        return frame
    height, width = frame.shape[:2]
    x, y, roi_width, roi_height = roi
    left, top = int(x * width), int(y * height)
    right = max(left + 1, round((x + roi_width) * width))
    bottom = max(top + 1, round((y + roi_height) * height))
    return frame[top:bottom, left:right]


def _frame_sharpness(jpeg: bytes, roi: tuple[float, float, float, float] | None) -> float:
    gray = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    region = _crop_roi(gray, roi)
    height, width = region.shape
    if max(width, height) > 640:
        scale = 640 / max(width, height)
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        region = cv2.resize(region, size, interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(region, cv2.CV_64F).var())


def _motion_anchors(
    capture: cv2.VideoCapture,
    fps: float,
    last: int,
    roi: tuple[float, float, float, float] | None,
) -> list[int]:
    stride = max(1, round(fps / MOTION_SCAN_HZ))
    windows: list[tuple[int, int, int, float]] = []
    previous = None
    for index in range(last + 1):
        if not capture.grab():
            break
        if index % stride:
            continue
        ok, frame = capture.retrieve()
        if not ok:
            previous = None
            continue
        gray = cv2.cvtColor(_crop_roi(frame, roi), cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (160, 90), interpolation=cv2.INTER_AREA)
        current = cv2.GaussianBlur(small, (5, 5), 0)
        if previous is not None:
            difference = cv2.absdiff(current, previous)
            changed = float(np.mean(difference >= MOTION_PIXEL_THRESHOLD))
            if changed >= MOTION_AREA_RATIO:
                if windows and index - windows[-1][1] <= fps * MOTION_GAP_SECONDS:
                    first, _, peak, peak_score = windows[-1]
                    if changed > peak_score:
                        peak, peak_score = index, changed
                    windows[-1] = (first, index, peak, peak_score)
                else:
                    windows.append((index, index, index, changed))
        previous = current

    if len(windows) > SAMPLE_COUNT:
        # Keep coverage across the clip when there are more windows than slots.
        windows = [windows[index] for index in _uniform_indexes(len(windows) - 1)]
    offset = max(1, round(fps * 0.2))
    after = [min(last, end + offset) for _, end, _, _ in windows]
    during = [peak for _, _, peak, _ in windows]
    before = [max(0, first - offset) for first, _, _, _ in windows]
    return list(dict.fromkeys(after + during + before))[:SAMPLE_COUNT]


def _inspect_frame(capture: cv2.VideoCapture, index: int) -> bytes | str:
    if not capture.set(cv2.CAP_PROP_POS_FRAMES, index):
        return "FRAME_UNAVAILABLE"
    ok, frame = capture.read()
    if not ok:
        return "FRAME_UNAVAILABLE"
    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        return "FRAME_ENCODING_FAILED"
    try:
        return inspect_image(encoded.tobytes(), check_faces_on_quality_failure=True)
    except ImageRejected as error:
        return error.code
    except ImageInspectionUnavailable:
        return "FRAME_INSPECTION_UNAVAILABLE"


def _face_blocked_indexes(
    inspected: dict[int, bytes | str], anchors: list[int], radius: int
) -> set[int]:
    faces = [index for index, frame in inspected.items() if frame == "FACE_DETECTED"]
    blocked_centers = set(faces)
    blocked_centers.update(
        anchor for anchor in anchors if any(abs(anchor - face) <= radius for face in faces)
    )
    return {
        index
        for index in inspected
        if any(abs(index - center) <= radius for center in blocked_centers)
    }


def _motion_samples(
    capture: cv2.VideoCapture,
    anchors: list[int],
    fps: float,
    last: int,
    roi: tuple[float, float, float, float] | None = None,
) -> list[tuple[int, bytes | str]]:
    step = max(1, round(fps * 0.08))
    uniform = _uniform_indexes(last)
    windows = {
        anchor: [
            anchor + offset
            for offset in (0, step, -step, 2 * step, -2 * step)
            if 0 <= anchor + offset <= last
        ]
        for anchor in anchors
    }
    # Check all candidate frames before choosing any frame for Vision. A later
    # face detection must also block previously encountered neighbouring frames.
    candidates = dict.fromkeys([index for window in windows.values() for index in window] + uniform)
    inspected = {index: _inspect_frame(capture, index) for index in candidates}
    blocked = _face_blocked_indexes(inspected, anchors, radius=2 * step)

    samples: list[tuple[int, bytes | str]] = []
    selected = set(anchors)
    for anchor, indexes in windows.items():
        if anchor in blocked:
            samples.append(
                (anchor, "FACE_DETECTED" if inspected[anchor] == "FACE_DETECTED" else "FACE_NEARBY")
            )
            continue
        best_index, best_frame = anchor, inspected[anchor]
        best_score = _frame_sharpness(best_frame, roi) if isinstance(best_frame, bytes) else -1.0
        for index in indexes[1:]:
            if index in selected or index in blocked:
                continue
            candidate = inspected[index]
            if isinstance(candidate, bytes):
                score = _frame_sharpness(candidate, roi)
                if score > best_score:
                    best_index, best_frame, best_score = index, candidate, score
        selected.add(best_index)
        samples.append((best_index, best_frame))

    for index in uniform:
        if index in selected or index in blocked:
            continue
        frame = inspected[index]
        if len(samples) < SAMPLE_COUNT:
            samples.append((index, frame))
        elif isinstance(frame, bytes):
            slot = next(
                (
                    i
                    for i, (original, value) in enumerate(samples)
                    if original not in blocked and isinstance(value, str)
                ),
                None,
            )
            if slot is not None:
                samples[slot] = (index, frame)

    return sorted(samples, key=lambda item: item[0])


def sample_frames(
    path: Path,
    *,
    sampling: str = "uniform",
    motion_roi: tuple[float, float, float, float] | None = None,
    on_uniform_fallback: Callable[[], None] | None = None,
) -> Iterator[tuple[float, bytes | str]]:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Video exceeds 50 MiB")
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("Video could not be opened")
        fps = capture.get(cv2.CAP_PROP_FPS)
        frame_count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        if not isfinite(fps) or not isfinite(frame_count) or fps <= 0 or frame_count < 1:
            raise ValueError("Video frame rate or length is unavailable")
        if frame_count / fps > MAX_DURATION_SECONDS:
            raise ValueError("Video exceeds 30 seconds")
        last = int(frame_count) - 1
        anchors = _motion_anchors(capture, fps, last, motion_roi) if sampling == "motion" else []
        if anchors:
            for index, frame in _motion_samples(capture, anchors, fps, last, motion_roi):
                yield round(index / fps, 3), frame
        else:
            if sampling == "motion" and on_uniform_fallback is not None:
                on_uniform_fallback()
            uniform = {index: _inspect_frame(capture, index) for index in _uniform_indexes(last)}
            radius = 2 * max(1, round(fps * 0.08))
            blocked = _face_blocked_indexes(uniform, [], radius)
            for index, frame in uniform.items():
                if index in blocked and frame != "FACE_DETECTED":
                    frame = "FACE_NEARBY"
                yield round(index / fps, 3), frame
    finally:
        capture.release()


def evaluate_video(
    path: Path,
    required: list[dict[str, str]],
    *,
    model: str,
    api_key: str | None = None,
    sampling: str = "uniform",
    motion_roi: tuple[float, float, float, float] | None = None,
) -> dict:
    start = perf_counter()
    frames = []
    calls = 0
    requested_ids = [item["ingredient_id"] for item in required]

    def count_call() -> bool:
        nonlocal calls
        calls += 1
        return True

    sampling_info = {"sampling": sampling, "effective_sampling": sampling}
    with closing(
        sample_frames(
            path,
            sampling=sampling,
            motion_roi=motion_roi,
            on_uniform_fallback=lambda: sampling_info.update(effective_sampling="uniform"),
        )
    ) as samples:
        for timestamp, frame in samples:
            row = {"time_seconds": timestamp}
            frames.append(row)
            if isinstance(frame, str):
                row["status"] = frame
                continue
            row["status"] = "quality_passed"
            if api_key is None:
                continue
            try:
                response = recognize_fridge(
                    frame, required, model=model, api_key=api_key, can_send=count_call
                )
            except InvalidVisionResponse:
                row["status"] = "vision_invalid_response"
                continue
            except VisionUnavailable:
                row["status"] = "vision_unavailable"
                continue
            row["status"] = response["photo_quality"]
            row["ingredients"] = {
                item["ingredient_id"]: item["status"] for item in response["ingredient_results"]
            }

    observations = {}
    for ingredient_id in requested_ids:
        times = [
            frame["time_seconds"]
            for frame in frames
            if frame.get("ingredients", {}).get(ingredient_id) == "confirmed"
        ]
        observations[ingredient_id] = {
            "observed_in_video": bool(times),
            "supporting_frame_times": times,
            "needs_parent_confirmation": True,
        }

    return {
        "input": path.name,
        "model": model if api_key else None,
        **sampling_info,
        "vision_attempts": calls,
        "frame_status_counts": dict(Counter(frame["status"] for frame in frames)),
        "frames": frames,
        "single_frame_baseline": frames[len(frames) // 2] if sampling == "uniform" else None,
        "observations": observations,
        "elapsed_seconds": round(perf_counter() - start, 3),
    }


def _inspect_label_region(jpeg: bytes, roi: tuple[float, float, float, float]) -> bytes | str:
    frame = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
    ok, encoded = cv2.imencode(".jpg", _crop_roi(frame, roi), [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        return "FRAME_ENCODING_FAILED"
    try:
        return inspect_image(encoded.tobytes())
    except ImageRejected as error:
        return error.code
    except ImageInspectionUnavailable:
        return "FRAME_INSPECTION_UNAVAILABLE"


def _evaluate_frame_details(
    path: Path,
    inspect: Callable[..., BaseModel],
    *,
    model: str,
    api_key: str,
    sampling: str,
    motion_roi: tuple[float, float, float, float] | None = None,
    label_roi: tuple[float, float, float, float] | None = None,
) -> dict:
    start = perf_counter()
    frames = []
    calls = 0
    sampling_info = {"sampling": sampling, "effective_sampling": sampling}
    with closing(
        sample_frames(
            path,
            sampling=sampling,
            motion_roi=motion_roi,
            on_uniform_fallback=lambda: sampling_info.update(effective_sampling="uniform"),
        )
    ) as samples:
        for timestamp, frame in samples:
            row = {"time_seconds": timestamp}
            frames.append(row)
            if isinstance(frame, str):
                row["status"] = frame
                continue
            if label_roi is not None:
                frame = _inspect_label_region(frame, label_roi)
                if isinstance(frame, str):
                    row["status"] = frame
                    row["stage"] = "label_crop"
                    continue
            calls += 1
            try:
                row.update(inspect(frame, model=model, api_key=api_key).model_dump())
            except (InvalidVisionResponse, ValueError):
                row["status"] = "vision_invalid_response"
                continue
            except VisionUnavailable:
                row["status"] = "vision_unavailable"
                continue
            row["status"] = "ok"

    return {
        "input": path.name,
        "model": model,
        **sampling_info,
        "vision_attempts": calls,
        "frames": frames,
        "elapsed_seconds": round(perf_counter() - start, 3),
    }


def evaluate_egg_tray(
    path: Path,
    *,
    model: str,
    api_key: str,
    sampling: str,
    motion_roi: tuple[float, float, float, float] | None = None,
) -> dict:
    result = _evaluate_frame_details(
        path,
        inspect_egg_tray,
        model=model,
        api_key=api_key,
        sampling=sampling,
        motion_roi=motion_roi,
    )
    result["egg_tray"] = summarize_egg_tray(result["frames"])
    return result


def _parse_roi(parser, option, coordinates) -> tuple[float, float, float, float] | None:
    if coordinates is None:
        return None
    x, y, width, height = coordinates
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < width <= 1 - x and 0 < height <= 1 - y):
        parser.error(f"{option} must describe a nonempty rectangle inside the frame")
    return x, y, width, height


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("videos", nargs="+", type=Path)
    parser.add_argument("--ingredients", type=Path, help="JSON list of ingredient_id/name objects")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--key-file", type=Path, help="Enable Vision with a local secret file")
    parser.add_argument("--sampling", choices=("uniform", "motion"), default="uniform")
    parser.add_argument(
        "--motion-roi",
        nargs=4,
        type=float,
        metavar=("X", "Y", "WIDTH", "HEIGHT"),
        help="Motion detection region as fractions of the frame, measured from the top left",
    )
    parser.add_argument(
        "--label-roi",
        nargs=4,
        type=float,
        metavar=("X", "Y", "WIDTH", "HEIGHT"),
        help="Label region to crop and inspect in each selected frame, as frame fractions",
    )
    parser.add_argument(
        "--single-package-name",
        help="Merge matching observations when the clip shows one selected package",
    )
    parser.add_argument(
        "--preview-conversation",
        action="store_true",
        help="Preview the existing parent confirmation graph with video observations",
    )
    parser.add_argument(
        "--parent-answer-file",
        type=Path,
        help="Optionally exercise resumption in this process with a test answer",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--count-egg-tray",
        action="store_true",
        help="Count visible eggs for a clip showing a single tray",
    )
    mode.add_argument(
        "--read-package-label",
        action="store_true",
        help="Read printed product name, declared weight and dates",
    )
    args = parser.parse_args()

    motion_roi = _parse_roi(parser, "--motion-roi", args.motion_roi)
    label_roi = _parse_roi(parser, "--label-roi", args.label_roi)
    if motion_roi is not None and args.sampling != "motion":
        parser.error("--motion-roi requires --sampling motion")
    if (
        label_roi is not None or args.single_package_name is not None
    ) and not args.read_package_label:
        parser.error("--label-roi and --single-package-name require --read-package-label")
    if args.single_package_name is not None and not args.single_package_name.strip():
        parser.error("--single-package-name must be nonempty")

    frame_details = args.count_egg_tray or args.read_package_label
    if frame_details and (not args.key_file or args.ingredients):
        parser.error("Tray and label modes require --key-file and take no ingredient list")
    if args.key_file and not (args.ingredients or frame_details):
        parser.error("Vision requires --ingredients")
    if args.parent_answer_file is not None and not args.preview_conversation:
        parser.error("--parent-answer-file requires --preview-conversation")
    if args.preview_conversation and (frame_details or not args.ingredients):
        parser.error("--preview-conversation is for the ingredient recognition mode")
    parent_answer = None
    if args.parent_answer_file is not None:
        parent_answer = json.loads(args.parent_answer_file.read_text(encoding="utf-8"))
        if not isinstance(parent_answer, dict):
            parser.error("--parent-answer-file must contain a JSON object")
    required = []
    if args.ingredients:
        required = json.loads(args.ingredients.read_text(encoding="utf-8"))
        if not isinstance(required, list) or not 1 <= len(required) <= 6:
            parser.error("Supply 1–6 ingredients")
        if any(
            not isinstance(item, dict)
            or set(item) != {"ingredient_id", "name"}
            or not all(isinstance(value, str) and value.strip() for value in item.values())
            for item in required
        ):
            parser.error("Each ingredient requires nonempty ingredient_id and name")
        if len({item["ingredient_id"] for item in required}) != len(required):
            parser.error("Ingredient IDs must be unique")

    api_key = args.key_file.read_text().strip() if args.key_file else None
    if args.key_file and not api_key:
        parser.error("The key file is empty")
    for path in args.videos:
        if args.read_package_label:
            result = _evaluate_frame_details(
                path,
                read_package_label,
                model=args.model,
                api_key=api_key,
                sampling=args.sampling,
                motion_roi=motion_roi,
                label_roi=label_roi,
            )
            if label_roi is not None:
                result["label_roi"] = label_roi
            if args.single_package_name is not None:
                result["single_package"] = summarize_single_package(
                    result["frames"], args.single_package_name.strip()
                )
            print(json.dumps(result, ensure_ascii=False))
            continue
        if args.count_egg_tray:
            result = evaluate_egg_tray(
                path,
                model=args.model,
                api_key=api_key,
                sampling=args.sampling,
                motion_roi=motion_roi,
            )
            print(json.dumps(result))
            continue
        result = evaluate_video(
            path,
            required,
            model=args.model,
            api_key=api_key,
            sampling=args.sampling,
            motion_roi=motion_roi,
        )
        if args.preview_conversation:
            result["confirmation_preview"] = preview_video_confirmation(
                required, result["observations"], parent_answer
            )
        print(json.dumps(result))


if __name__ == "__main__":
    main()
