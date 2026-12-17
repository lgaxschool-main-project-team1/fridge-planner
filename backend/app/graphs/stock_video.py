"""Stock video (``stock_video``): fridge videos -> in/out suggestions (and clean 개 counts).

R6 (#125 (가), 2026-12-15). Same shape as ``stock_scan``: no wait point, the job reads
the videos once (upload order) and ends. The parent then saves each ingredient with the
existing stock API, so the household stock only changes by an explicit parent action.
With a camera on the fridge (LG proposal) the same graph would run per recorded clip.
"""

from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph

from app.graphs.state import CommonState
from app.tools.stock_video import BASIS, MAX_VIDEOS, VIDEO_CONSENT_VERSION, suggest_presence


class StockVideoTools(Protocol):
    def consent_ok(self) -> bool: ...

    def stock_names(self) -> dict[str, str]: ...

    def stock_counts(self) -> dict[str, int | None] | None:
        """Present stock in whole 개 (None: no count), or None when it cannot be read."""
        ...

    def stock_versions(self) -> dict[str, int] | None:
        """Stock row version per ingredient (0 = no row), or None when it cannot be read."""
        ...

    def read_videos(self, video_ids: list[str]) -> list[dict[str, Any]]:
        """Per video ``{"video_id", "status", "events"}``; originals are deleted."""
        ...

    def discard_videos(self, video_ids: list[str]) -> None:
        """Delete the originals without reading them."""
        ...

    def map_scanned_items(self, items: list[dict[str, Any]]) -> dict[str, list[dict]]: ...


class StockVideoState(CommonState, total=False):
    video_ids: list[str]
    video_consent_version: str
    result: dict[str, Any] | None


def build_stock_video_graph(tools: StockVideoTools, checkpointer):
    if checkpointer is None:
        raise ValueError("stock video needs a checkpointer (job ledger and replay)")

    def scan(state: StockVideoState) -> dict[str, Any]:
        video_ids = state.get("video_ids")
        if (
            not isinstance(video_ids, list)
            or not 1 <= len(video_ids) <= MAX_VIDEOS
            or not all(isinstance(video_id, str) and video_id for video_id in video_ids)
        ):
            raise ValueError("video_ids must list 1~5 uploaded videos")
        if state.get("video_consent_version") != VIDEO_CONSENT_VERSION or not tools.consent_ok():
            # Originals are still removed; nothing is sent out without current consent.
            tools.discard_videos(video_ids)
            return {
                "stage": "scan",
                "result": {"status": "unavailable", "reason": "vision_unavailable"},
            }
        reads = tools.read_videos(video_ids)
        videos = [{"video_id": row["video_id"], "status": row["status"]} for row in reads]
        if not any(row["status"] == "ok" for row in reads):
            unavailable = {"vision_unavailable", "vision_invalid_response", "local_checks_only"}
            reason = (
                "vision_unavailable"
                if any(row["status"] in unavailable for row in reads)
                else "unreadable"
            )
            status = "unavailable" if reason == "vision_unavailable" else "retake"
            return {
                "stage": "scan",
                "result": {"status": status, "reason": reason, "videos": videos},
            }
        merged = suggest_presence(
            [row["events"] for row in reads if row["status"] == "ok"],
            tools.stock_names(),
            tools.map_scanned_items,
            tools.stock_counts(),
            tools.stock_versions(),
        )
        return {
            "stage": "scan",
            "result": {"status": "ok", "basis": BASIS, "videos": videos, **merged},
        }

    graph = StateGraph(StockVideoState)
    graph.add_node("scan", scan)
    graph.add_edge(START, "scan")
    graph.add_edge("scan", END)
    return graph.compile(checkpointer=checkpointer)
