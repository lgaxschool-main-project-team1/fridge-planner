"""Evaluate a local overhead video with the existing fridge Vision contract."""

import argparse
import json
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from math import isfinite
from pathlib import Path
from time import perf_counter

import cv2

from app.tools.errors import VisionUnavailable
from app.tools.fridge_vision import recognize_fridge
from app.tools.images.validation import ImageInspectionUnavailable, ImageRejected, inspect_image

MAX_DURATION_SECONDS = 30
MAX_FILE_BYTES = 50 * 1024 * 1024
SAMPLE_COUNT = 8


def sample_frames(path: Path) -> Iterator[tuple[float, bytes | str]]:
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
        indexes = sorted(
            {round(last * index / (SAMPLE_COUNT - 1)) for index in range(SAMPLE_COUNT)}
        )
        for index in indexes:
            timestamp = round(index / fps, 3)
            if not capture.set(cv2.CAP_PROP_POS_FRAMES, index):
                yield timestamp, "FRAME_UNAVAILABLE"
                continue
            ok, frame = capture.read()
            if not ok:
                yield timestamp, "FRAME_UNAVAILABLE"
                continue
            ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                yield timestamp, "FRAME_ENCODING_FAILED"
                continue
            try:
                yield timestamp, inspect_image(encoded.tobytes())
            except ImageRejected as error:
                yield timestamp, error.code
            except ImageInspectionUnavailable:
                yield timestamp, "FRAME_INSPECTION_UNAVAILABLE"
    finally:
        capture.release()


def evaluate_video(
    path: Path,
    required: list[dict[str, str]],
    *,
    model: str,
    api_key: str | None = None,
) -> dict:
    start = perf_counter()
    frames = []
    calls = 0
    requested_ids = [item["ingredient_id"] for item in required]

    def count_call() -> bool:
        nonlocal calls
        calls += 1
        return True

    with closing(sample_frames(path)) as samples:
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
            except VisionUnavailable:
                row["status"] = "vision_unavailable"
                continue
            row["status"] = response["photo_quality"]
            row["ingredients"] = {
                item["ingredient_id"]: item["status"] for item in response["ingredient_results"]
            }

    # A fixed midpoint sample provides a single-frame comparison, even when rejected.
    midpoint = frames[len(frames) // 2]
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
        "vision_attempts": calls,
        "frame_status_counts": dict(Counter(frame["status"] for frame in frames)),
        "frames": frames,
        "single_frame_baseline": midpoint,
        "observations": observations,
        "elapsed_seconds": round(perf_counter() - start, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("videos", nargs="+", type=Path)
    parser.add_argument("--ingredients", type=Path, help="JSON list of ingredient_id/name objects")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--key-file", type=Path, help="Enable Vision with a local secret file")
    args = parser.parse_args()

    if args.key_file and not args.ingredients:
        parser.error("Vision requires --ingredients")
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
        print(json.dumps(evaluate_video(path, required, model=args.model, api_key=api_key)))


if __name__ == "__main__":
    main()
