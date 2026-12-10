"""OpenAI client for the A3 planning agent (R2, #328). Off by default.

It runs only when ``ONEEAT_PLANNER_AI=on``, ``ONEEAT_PLANNER_AI_MODEL`` is set and
the existing Vision key file can be read. Limits follow the A6 supervisor
(#328): one call, no retry, an 8-second deadline for the whole call, 512 output
tokens, low reasoning, ``store`` off. Only the context from ``app.graphs.menu_planner`` is sent.
"""

import json
import os
from pathlib import Path
from typing import Any

from app.tools.fridge_supervisor_ai import (
    KEY_FILE_ENV,
    MAX_OUTPUT_TOKENS,
    TIMEOUT_SECONDS,
    call_with_deadline,
)
from app.tools.vision_response import read_vision_key, response_text

SWITCH_ENV = "ONEEAT_PLANNER_AI"
MODEL_ENV = "ONEEAT_PLANNER_AI_MODEL"
SCHEMA_NAME = "menu_planner_order"

_PROMPT = (Path(__file__).with_name("menu_planner_prompt.md")).read_text(encoding="utf-8")


def _schema(refs: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "order": {"type": "array", "items": {"type": "string", "enum": refs}},
            "note": {"type": "string"},
        },
        "required": ["order", "note"],
        "additionalProperties": False,
    }


class OpenAIMenuPlanner:
    """``MenuPlanner`` backed by the Responses API with a strict JSON schema."""

    def __init__(self, model: str, api_key: str, *, timeout: int = TIMEOUT_SECONDS):
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "OpenAIMenuPlanner | None":
        if os.environ.get(SWITCH_ENV, "").strip().lower() != "on":
            return None
        model = os.environ.get(MODEL_ENV, "").strip()
        api_key = read_vision_key(os.environ.get(KEY_FILE_ENV, ""))
        if not model or not api_key:
            return None
        return cls(model, api_key)

    def payload(self, context: dict[str, Any], menus: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "model": self.model,
            "store": False,
            "reasoning": {"effort": "low"},
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "instructions": _PROMPT,
            "input": json.dumps({**context, "menus": menus}, ensure_ascii=False),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": SCHEMA_NAME,
                    "strict": True,
                    "schema": _schema([menu["menu_ref"] for menu in menus]),
                }
            },
        }

    def order(self, context: dict[str, Any], menus: list[dict[str, Any]]) -> dict[str, Any]:
        payload = self.payload(context, menus)
        raw = call_with_deadline(
            lambda: response_text(payload, self.api_key, timeout=self.timeout), self.timeout
        )
        answer = json.loads(raw)
        if not isinstance(answer, dict):
            raise ValueError("Planner answer is not an object")
        return answer
