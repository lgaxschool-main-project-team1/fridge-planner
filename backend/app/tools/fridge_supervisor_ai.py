"""OpenAI client for the A6 supervisor agent (R2, #328).

Off by default. It runs only when ``ONEEAT_SUPERVISOR_AI=on``, a model is set in
``ONEEAT_SUPERVISOR_AI_MODEL`` (separate from the Vision model, R1/R6 on #328) and
the existing Vision key file (``ONEEAT_FRIDGE_VISION_KEY_FILE``) can be read.

Limits agreed on #328: one call per choice point, no retry, 8 seconds, 512 output
tokens. The 8 seconds is a wall-clock deadline for the whole call
(``call_with_deadline``, R3 review on #334); the socket timeout alone applies per
connect/read step. Past the deadline the graph uses the rule decision at once and
the abandoned request ends by itself within its socket timeout.

The request carries only the context built by ``app.graphs.fridge_supervisor``:
ingredient names, statuses, reasons, hints, photo issue types and rounds left.
No photo, household, user ID or allergy text is sent. ``store`` is off.
"""

import json
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from app.tools.vision_response import read_vision_key, response_text

SWITCH_ENV = "ONEEAT_SUPERVISOR_AI"
MODEL_ENV = "ONEEAT_SUPERVISOR_AI_MODEL"
KEY_FILE_ENV = "ONEEAT_FRIDGE_VISION_KEY_FILE"
TIMEOUT_SECONDS = 8
MAX_OUTPUT_TOKENS = 512
# A distinct schema name keeps supervisor usage apart from Vision in the Worker logs.
SCHEMA_NAME = "fridge_supervisor_choice"

_PROMPT = (Path(__file__).with_name("fridge_supervisor_prompt.md")).read_text(encoding="utf-8")


def call_with_deadline(call: Callable[[], str], deadline: float = TIMEOUT_SECONDS) -> str:
    """Run ``call`` and raise ``TimeoutError`` if it is not done within ``deadline`` seconds."""
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="oneeat-agent-call")
    try:
        return executor.submit(call).result(timeout=deadline)
    finally:
        # Do not wait for a late request; the graph falls back to the rule right away.
        executor.shutdown(wait=False, cancel_futures=True)


def _schema(option_ids: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "option_id": {"type": "string", "enum": option_ids},
            "note": {"type": "string"},
        },
        "required": ["option_id", "note"],
        "additionalProperties": False,
    }


class OpenAIFridgeSupervisor:
    """``FridgeSupervisor`` backed by the Responses API with a strict JSON schema."""

    def __init__(self, model: str, api_key: str, *, timeout: int = TIMEOUT_SECONDS):
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "OpenAIFridgeSupervisor | None":
        """None unless the switch is on and the model and key are both available."""
        if os.environ.get(SWITCH_ENV, "").strip().lower() != "on":
            return None
        model = os.environ.get(MODEL_ENV, "").strip()
        api_key = read_vision_key(os.environ.get(KEY_FILE_ENV, ""))
        if not model or not api_key:
            return None
        return cls(model, api_key)

    def payload(self, context: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "model": self.model,
            "store": False,
            # Low effort: reasoning tokens count toward the 512-token output cap.
            "reasoning": {"effort": "low"},
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "instructions": _PROMPT,
            "input": json.dumps({**context, "options": options}, ensure_ascii=False),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": SCHEMA_NAME,
                    "strict": True,
                    "schema": _schema([option["option_id"] for option in options]),
                }
            },
        }

    def choose(self, context: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any]:
        payload = self.payload(context, options)
        raw = call_with_deadline(
            lambda: response_text(payload, self.api_key, timeout=self.timeout), self.timeout
        )
        answer = json.loads(raw)
        if not isinstance(answer, dict):
            raise ValueError("Supervisor answer is not an object")
        return answer
