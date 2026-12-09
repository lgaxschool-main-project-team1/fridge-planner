"""OpenAI clients for the A7 supervisor, planning and shopping agents (R2, #328).

Off by default. It runs only when ``ONEEAT_A7_AI=on``, a model is set in
``ONEEAT_A7_AI_MODEL`` and the existing Vision key file can be read. The switch
is separate from A3 (PM, #328). Each call follows the A6 limits: no retry, a
wall-clock deadline (at most 8 seconds, less when the A7 budget is nearly used),
512 output tokens, low reasoning, ``store`` off. Only the context built by
``app.graphs.alternative_coordinator`` is sent.
"""

import json
import math
import os
from pathlib import Path
from typing import Any

from app.tools.fridge_supervisor_ai import KEY_FILE_ENV, MAX_OUTPUT_TOKENS, call_with_deadline
from app.tools.vision_response import read_vision_key, response_text

SWITCH_ENV = "ONEEAT_A7_AI"
MODEL_ENV = "ONEEAT_A7_AI_MODEL"
# Distinct schema names keep each agent apart from Vision in the Worker logs.
SCHEMA_ROUTE = "a7_supervisor_route"
SCHEMA_PICK = "a7_planner_pick"
SCHEMA_SHOP = "a7_shopping_opinion"
SCHEMA_REVIEW = "a7_supervisor_review"
SCHEMA_INTEGRATE = "a7_supervisor_integrate"

_HERE = Path(__file__).parent
_SUPERVISOR = (_HERE / "alternative_supervisor_prompt.md").read_text(encoding="utf-8")
_PLANNER = (_HERE / "alternative_planner_prompt.md").read_text(encoding="utf-8")
_SHOPPING = (_HERE / "alternative_shopping_prompt.md").read_text(encoding="utf-8")


def _enum_schema(fields: dict[str, list[str]]) -> dict[str, Any]:
    properties: dict[str, Any] = {
        name: {"type": "string", "enum": values} for name, values in fields.items()
    }
    properties["note"] = {"type": "string"}
    return {
        "type": "object",
        "properties": properties,
        "required": [*fields, "note"],
        "additionalProperties": False,
    }


class OpenAIAlternativeAgents:
    """``AlternativeAgents`` backed by the Responses API with strict JSON schemas."""

    def __init__(self, model: str, api_key: str):
        self.model = model
        self.api_key = api_key

    @classmethod
    def from_env(cls) -> "OpenAIAlternativeAgents | None":
        """None unless the switch is on and the model and key are both available."""
        if os.environ.get(SWITCH_ENV, "").strip().lower() != "on":
            return None
        model = os.environ.get(MODEL_ENV, "").strip()
        api_key = read_vision_key(os.environ.get(KEY_FILE_ENV, ""))
        if not model or not api_key:
            return None
        return cls(model, api_key)

    def payload(
        self, prompt: str, schema_name: str, schema: dict[str, Any], data: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "model": self.model,
            "store": False,
            "reasoning": {"effort": "low"},
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "instructions": prompt,
            "input": json.dumps(data, ensure_ascii=False),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                }
            },
        }

    def _ask(
        self,
        prompt: str,
        schema_name: str,
        fields: dict[str, list[str]],
        data: dict[str, Any],
        deadline: float,
    ) -> dict[str, Any]:
        payload = self.payload(prompt, schema_name, _enum_schema(fields), data)
        socket_timeout = max(1, math.ceil(deadline))
        raw = call_with_deadline(
            lambda: response_text(payload, self.api_key, timeout=socket_timeout), deadline
        )
        answer = json.loads(raw)
        if not isinstance(answer, dict):
            raise ValueError("A7 agent answer is not an object")
        return answer

    def supervisor_route(self, context, routes, *, deadline):
        data = {**context, "task": "route", "routes": routes}
        return self._ask(_SUPERVISOR, SCHEMA_ROUTE, {"route": routes}, data, deadline)

    def plan_pick(self, context, menus, *, deadline):
        refs = [menu["menu_ref"] for menu in menus]
        data = {**context, "menus": menus}
        return self._ask(_PLANNER, SCHEMA_PICK, {"menu_ref": refs}, data, deadline)

    def shop_opinion(self, context, items, *, deadline):
        opinions = ["recommend_buy", "not_recommended"]
        data = {**context, "shopping_items": items}
        return self._ask(_SHOPPING, SCHEMA_SHOP, {"opinion": opinions}, data, deadline)

    def supervisor_review(self, context, picked, others, *, deadline):
        data = {**context, "task": "review", "picked": picked, "other_menus": others}
        fields = {"decision": ["accept", "repick"]}
        return self._ask(_SUPERVISOR, SCHEMA_REVIEW, fields, data, deadline)

    def supervisor_integrate(self, context, options, opinions, *, deadline):
        refs = [option["option_ref"] for option in options]
        data = {**context, "task": "integrate", "options": options, "opinions": opinions}
        fields = {"recommended": refs, "alternative": refs}
        return self._ask(_SUPERVISOR, SCHEMA_INTEGRATE, fields, data, deadline)
