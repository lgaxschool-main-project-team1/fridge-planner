"""Read one bounded structured result from the Vision provider."""

import json
import logging
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from time import perf_counter

from app.tools.errors import VisionUnavailable

_RESPONSE_BYTES = 128 * 1024
logger = logging.getLogger(__name__)


def _usage_count(mapping, key: str) -> int | None:
    if not isinstance(mapping, dict):
        return None
    count = mapping.get(key)
    return count if type(count) is int and count >= 0 else None


def _report_usage(payload: dict, response: dict, elapsed: float) -> None:
    usage = response.get("usage")
    format_config = payload.get("text", {}).get("format", {})
    logger.info(
        "Vision usage model=%s schema=%s completed=%s input_tokens=%s "
        "cached_input_tokens=%s output_tokens=%s elapsed_ms=%d",
        payload.get("model"),
        format_config.get("name"),
        response.get("status") == "completed",
        _usage_count(usage, "input_tokens"),
        _usage_count(usage.get("input_tokens_details"), "cached_tokens")
        if isinstance(usage, dict)
        else None,
        _usage_count(usage, "output_tokens"),
        round(elapsed * 1000),
    )


def _report_failure(payload: dict, reason: str, started: float, *, http_status=None) -> None:
    logger.warning(
        "Vision provider error model=%s schema=%s reason=%s http_status=%s elapsed_ms=%d",
        payload.get("model"),
        payload.get("text", {}).get("format", {}).get("name"),
        reason,
        http_status,
        round((perf_counter() - started) * 1000),
    )


def read_vision_key(path: str) -> str:
    if not path.strip():
        return ""
    try:
        return Path(path.strip()).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def response_text(
    payload: dict, api_key: str, *, timeout: int = 25, max_bytes: int = _RESPONSE_BYTES
) -> str:
    started = perf_counter()
    try:
        with closing(HTTPSConnection("api.openai.com", timeout=timeout)) as connection:
            connection.request(
                "POST",
                "/v1/responses",
                body=json.dumps(payload, ensure_ascii=False).encode(),
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            )
            with connection.getresponse() as response:
                if response.status != 200:
                    _report_failure(payload, "http_error", started, http_status=response.status)
                    raise VisionUnavailable("Vision provider request failed")
                data = response.read(max_bytes + 1)
    except (OSError, HTTPException) as error:
        reason = "timeout" if isinstance(error, TimeoutError) else "connection_error"
        _report_failure(payload, reason, started)
        raise VisionUnavailable("Vision provider connection failed") from None
    if len(data) > max_bytes:
        _report_failure(payload, "response_too_large", started)
        raise ValueError("Vision response exceeded size limit")
    try:
        body = json.loads(data)
    except (ValueError, UnicodeError):
        _report_failure(payload, "invalid_json", started)
        raise
    if isinstance(body, dict):
        _report_usage(payload, body, perf_counter() - started)
    else:
        _report_failure(payload, "invalid_response", started)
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
