"""Stock scan (``stock_scan``): one fridge photo -> ingredient suggestions for the parent.

R6 (#329, A0 first-use registration). No wait point: the job reads the photo once
and ends. The parent then picks and saves ingredients with the existing stock API,
so the household stock only changes by an explicit parent action.

Order (CLAUDE.md photo rules): OpenCV quality -> face check -> Vision -> JSON
validation -> catalog ID mapping -> parent confirmation (in the app).
Presence only: the result never carries quantity, freshness or expiry.
"""

from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph

from app.graphs.state import CommonState
from app.tools.errors import InvalidVisionResponse, VisionUnavailable

BASIS = "photo_suggestion"  # screen: "사진에서 보인 재료 · 맞는지 확인해 주세요"


class StockScanTools(Protocol):
    def check_photo_quality(self, image_id: str) -> dict[str, Any]:
        """OpenCV quality + face check + consent; ``{"ok": bool, "reason": str | None}``."""
        ...

    def list_visible_ingredients(self, image_id: str) -> dict[str, Any]:
        """Validated Vision output: ``{"photo_quality", "items": [{"name", "status"}]}``."""
        ...

    def map_scanned_items(self, items: list[dict[str, Any]]) -> dict[str, list[dict]]:
        """Catalog mapping: ``{"recognized": [...], "unmatched": [...]}``."""
        ...


class StockScanState(CommonState, total=False):
    image_id: str
    result: dict[str, Any] | None


def build_stock_scan_graph(tools: StockScanTools, checkpointer):
    if checkpointer is None:
        raise ValueError("stock scan needs a checkpointer (job ledger and replay)")

    def scan(state: StockScanState) -> dict[str, Any]:
        image_id = state.get("image_id")
        if not isinstance(image_id, str) or not image_id:
            raise ValueError("image_id is required")
        quality = tools.check_photo_quality(image_id)
        if not quality.get("ok"):
            reason = quality.get("reason") or "photo_unavailable"
            status = (
                "unavailable" if reason in {"vision_unavailable", "photo_unavailable"} else "retake"
            )
            return {"stage": "scan", "result": {"status": status, "reason": reason}}
        try:
            vision = tools.list_visible_ingredients(image_id)
        except InvalidVisionResponse:  # a VisionUnavailable subclass: check it first
            return {
                "stage": "scan",
                "result": {"status": "unavailable", "reason": "invalid_response"},
            }
        except VisionUnavailable:
            return {
                "stage": "scan",
                "result": {"status": "unavailable", "reason": "vision_unavailable"},
            }
        if vision["photo_quality"] != "ok":
            return {"stage": "scan", "result": {"status": "retake", "reason": "unreadable"}}
        mapped = tools.map_scanned_items(vision["items"])
        return {
            "stage": "scan",
            "result": {
                "status": "ok",
                "basis": BASIS,
                "recognized": mapped["recognized"],
                "unmatched": mapped["unmatched"],
            },
        }

    graph = StateGraph(StockScanState)
    graph.add_node("scan", scan)
    graph.add_edge(START, "scan")
    graph.add_edge("scan", END)
    return graph.compile(checkpointer=checkpointer)
