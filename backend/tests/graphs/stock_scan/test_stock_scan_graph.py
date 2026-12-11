"""Stock scan graph (#329): photo checks -> Vision names -> catalog mapping, no wait point."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import GRAPH_BUILDERS, build_graph
from app.graphs.stock_scan import BASIS, build_stock_scan_graph
from app.tools.errors import InvalidVisionResponse, VisionUnavailable


class Tools:
    def __init__(self, quality=None, vision=None, error=None):
        self.quality = quality or {"ok": True, "reason": None}
        self.vision = vision or {
            "photo_quality": "ok",
            "items": [{"name": "양파", "status": "confirmed"}],
        }
        self.error = error
        self.calls = []

    def check_photo_quality(self, image_id):
        self.calls.append(("quality", image_id))
        return self.quality

    def list_visible_ingredients(self, image_id):
        self.calls.append(("vision", image_id))
        if self.error:
            raise self.error
        return self.vision

    def map_scanned_items(self, items):
        self.calls.append(("map", [item["name"] for item in items]))
        return {
            "recognized": [
                {"ingredient_id": "onion", "name": "양파", "seen_as": "양파", "status": "confirmed"}
            ],
            "unmatched": [],
        }


def run(tools):
    graph = build_graph("stock_scan", tools, checkpointer=InMemorySaver())
    return graph.invoke(
        {"job_id": "job-1", "household_id": "home", "graph": "stock_scan", "image_id": "img-1"},
        {"configurable": {"thread_id": "job-1"}},
    )


def test_registry_runs_the_stock_scan_graph():
    assert GRAPH_BUILDERS["stock_scan"] is build_stock_scan_graph


def test_scan_checks_the_photo_before_vision_and_returns_suggestions_only():
    tools = Tools()
    output = run(tools)

    assert [call[0] for call in tools.calls] == ["quality", "vision", "map"]
    assert "__interrupt__" not in output
    assert output["result"] == {
        "status": "ok",
        "basis": BASIS,
        "recognized": [
            {"ingredient_id": "onion", "name": "양파", "seen_as": "양파", "status": "confirmed"}
        ],
        "unmatched": [],
    }


@pytest.mark.parametrize(
    ("quality", "status"),
    [
        ({"ok": False, "reason": "image_face"}, "retake"),
        ({"ok": False, "reason": "image_lighting"}, "retake"),
        ({"ok": False, "reason": "vision_unavailable"}, "unavailable"),
        ({"ok": False, "reason": "photo_unavailable"}, "unavailable"),
    ],
)
def test_a_rejected_photo_never_reaches_vision(quality, status):
    tools = Tools(quality=quality)
    assert run(tools)["result"] == {"status": status, "reason": quality["reason"]}
    assert [call[0] for call in tools.calls] == ["quality"]


@pytest.mark.parametrize(
    ("tools", "result"),
    [
        (
            Tools(error=VisionUnavailable("off")),
            {"status": "unavailable", "reason": "vision_unavailable"},
        ),
        (
            Tools(error=InvalidVisionResponse("bad")),
            {"status": "unavailable", "reason": "invalid_response"},
        ),
        (
            Tools(vision={"photo_quality": "unreadable", "items": []}),
            {"status": "retake", "reason": "unreadable"},
        ),
    ],
)
def test_vision_failures_end_without_mapping(tools, result):
    assert run(tools)["result"] == result
    assert "map" not in [call[0] for call in tools.calls]


def test_scan_needs_a_checkpointer():
    with pytest.raises(ValueError):
        build_stock_scan_graph(Tools(), checkpointer=None)
