"""Run #97's public T-M02 development fixture through the Responses API."""

import argparse
import getpass
import json
import os
import sys
import tempfile
from contextlib import closing
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageEnhance

from app.tools.images.validation import inspect_image
from app.tools.meal_plan_vision import MealPlanVisionResult
from app.tools.schedule_vision import PROMPT, PROMPT_PATH, schedule_vision_payload

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / "docs/vision/t-m02/images/T-M02.png"
INPUT_SHA256 = "1ceb27da1a2bf834f82e28f3e0d69226b07321cde4ac7a2b5a05b9abf495c4a0"
BRIGHTNESS_FACTOR = 0.9
MAX_RESPONSE_BYTES = 1024 * 1024


def prepare_input(image_format: str = "png") -> tuple[bytes, str, dict]:
    source = INPUT.read_bytes()
    if sha256(source).hexdigest() != INPUT_SHA256:
        raise ValueError("T-M02 source image hash mismatch")

    upload_jpeg = image_format == "upload-jpeg"
    brightness_factor = 1.0 if upload_jpeg else BRIGHTNESS_FACTOR
    with Image.open(BytesIO(source)) as image:
        if image.format != "PNG" or image.size != (3200, 4528):
            raise ValueError("Unexpected T-M02 image format or dimensions")
        if not upload_jpeg:
            adjusted = ImageEnhance.Brightness(image.convert("RGB")).enhance(brightness_factor)
            with BytesIO() as buffer:
                adjusted.save(buffer, format="PNG")
                source = buffer.getvalue()

    jpeg = inspect_image(source, document=upload_jpeg)
    sent_format = "png" if image_format == "png" else "jpeg"
    sent_image = jpeg if sent_format == "jpeg" else source
    return (
        sent_image,
        PROMPT,
        {
            "input_id": "T-M02",
            "source_sha256": INPUT_SHA256,
            "sent_image_format": sent_format,
            "input_mode": image_format,
            "sent_image_sha256": sha256(sent_image).hexdigest(),
            "dimensions": [3200, 4528],
            "brightness_factor": brightness_factor,
            "prompt_file": str(PROMPT_PATH.relative_to(ROOT)),
            "prompt_sha256": sha256(PROMPT.encode()).hexdigest(),
        },
    )


def request_response(payload: dict, api_key: str) -> tuple[int, bytes]:
    with closing(HTTPSConnection("api.openai.com", timeout=180)) as connection:
        connection.request(
            "POST",
            "/v1/responses",
            body=json.dumps(payload, ensure_ascii=False).encode(),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        with connection.getresponse() as response:
            return response.status, response.read(MAX_RESPONSE_BYTES + 1)


def parse_output(body: dict) -> MealPlanVisionResult:
    if body.get("status") != "completed":
        raise ValueError("Responses API did not complete this request")
    output = body.get("output")
    if not isinstance(output, list):
        raise TypeError("Response has no output")
    texts = [
        part.get("text")
        for item in output
        if isinstance(item, dict)
        and item.get("type") == "message"
        and isinstance(item.get("content"), list)
        for part in item["content"]
        if isinstance(part, dict) and part.get("type") == "output_text"
    ]
    if len(texts) != 1 or not isinstance(texts[0], str):
        raise ValueError("Expected one structured response")
    return MealPlanVisionResult.model_validate_json(texts[0])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument(
        "--image-format",
        choices=("png", "jpeg", "upload-jpeg"),
        default="png",
        help="Send adjusted PNG/JPEG or an unadjusted JPEG using the schedule upload policy",
    )
    parser.add_argument(
        "--check-inputs", action="store_true", help="Validate the local fixture only"
    )
    args = parser.parse_args()
    sent_image, prompt, metadata = prepare_input(args.image_format)
    print(json.dumps(metadata, ensure_ascii=False), flush=True)
    print("PASS T-M02 input hash, OpenCV quality and YuNet face checks", flush=True)
    if args.check_inputs:
        return 0

    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key and sys.stdin.isatty():
        api_key = getpass.getpass("OpenAI API key: ").strip()
    if not api_key:
        parser.error("Set OPENAI_API_KEY or run in a terminal to enter it securely.")

    output = Path(tempfile.mkdtemp(prefix="oneeat-tm02-results-"))
    print(f"Results: {output}", flush=True)
    metadata_path = output / "run.json"
    metadata.update({"model_requested": args.model, "reasoning_effort": "medium"})
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "prompt.txt").write_text(prompt, encoding="utf-8")
    payload = schedule_vision_payload(
        sent_image, model=args.model, image_format="png" if args.image_format == "png" else "jpeg"
    )
    try:
        status, raw = request_response(payload, api_key)
    except (HTTPException, OSError) as exc:
        failure = "timeout" if isinstance(exc, TimeoutError) else "connection_failed"
        metadata.update({"failure": failure, "contract_valid": False})
        metadata_path.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"T-M02 Responses API request failed ({failure})", file=sys.stderr)
        return 1
    if len(raw) > MAX_RESPONSE_BYTES:
        print("T-M02 response exceeded size limit", file=sys.stderr)
        return 1
    (output / "tm02_raw_response.json").write_bytes(raw)
    if status != 200:
        print(f"T-M02 Responses API returned HTTP {status}", file=sys.stderr)
        return 1
    try:
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise TypeError("Expected a response object")
        metadata.update(
            {"model_reported": body.get("model"), "provider_status": body.get("status")}
        )
        result = parse_output(body)
    except (KeyError, TypeError, ValueError):
        metadata["contract_valid"] = False
        metadata_path.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            "T-M02 response failed contract validation. See tm02_raw_response.json.",
            file=sys.stderr,
        )
        return 1
    (output / "tm02_response.json").write_text(
        result.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    metadata.update(
        {
            "contract_valid": True,
            "cells": len(result.cells),
            "cells_needing_review": sum(cell.status == "needs_review" for cell in result.cells),
        }
    )
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PASS T-M02 response contract, {len(result.cells)} cells. Results: {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
