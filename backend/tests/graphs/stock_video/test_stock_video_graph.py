"""Stock video graph (#125 (가)): fridge videos -> in/out presence suggestions, no wait point."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import GRAPH_BUILDERS, build_graph
from app.graphs.stock_video import build_stock_video_graph
from app.tools.stock_video import BASIS, suggest_presence

NAMES = {"egg": "달걀", "onion": "양파", "tofu": "두부"}


def event(direction, ingredient_id=None, name=None, **extra):
    return {
        "time_seconds": extra.pop("t", 1.0),
        "direction": direction,
        "ingredient_id": ingredient_id,
        "new_item_name": name,
        "is_food": extra.pop("is_food", True),
        "contents_unidentified": extra.pop("contents_unidentified", False),
        "review_reasons": extra.pop("review_reasons", []),
        **extra,
    }


def map_names(items):
    recognized = [
        {"ingredient_id": "tofu", "name": "두부", "seen_as": item["name"], "status": "confirmed"}
        for item in items
        if item["name"] == "두부"
    ]
    unmatched = [
        {
            "name": item["name"],
            "status": "confirmed",
            "reason": "not_in_dictionary",
            "suggestions": [],
        }
        for item in items
        if item["name"] != "두부"
    ]
    return {"recognized": recognized, "unmatched": unmatched}


def test_last_movement_wins_and_out_is_asked_without_a_default():
    merged = suggest_presence(
        [
            [event("in", "egg"), event("in", "onion", t=2)],
            # Second video: eggs go out; quantity rules do not matter for presence.
            [event("out", "egg", review_reasons=["quantity_missing_or_invalid"])],
        ],
        NAMES,
        map_names,
    )
    assert merged["items"] == [
        {"ingredient_id": "onion", "name": "양파", "direction": "in", "suggested_present": True},
        {"ingredient_id": "egg", "name": "달걀", "direction": "out", "suggested_present": None},
    ]
    assert merged["review"] == merged["unmatched"] == []


def test_new_names_map_to_the_dictionary_and_unclear_events_go_to_review():
    merged = suggest_presence(
        [
            [
                event("in", name="두부"),
                event("in", name="냉동 만두"),
                event("uncertain", "egg"),
                event("in", contents_unidentified=True, is_food=False),
                event("in", "onion", review_reasons=["unknown_ingredient_id"]),
                event("in", name="주방세제", is_food=False),
            ]
        ],
        NAMES,
        map_names,
    )
    assert [item["ingredient_id"] for item in merged["items"]] == ["tofu"]
    assert [row["reason"] for row in merged["review"]] == [
        "direction_uncertain",
        "unidentified",
        "unidentified",
    ]
    assert [row["name"] for row in merged["unmatched"]] == ["냉동 만두"]


class Tools:
    def __init__(self, reads=None, consent=True):
        self.reads = reads
        self.consent = consent
        self.discarded = []

    def consent_ok(self):
        return self.consent

    def stock_names(self):
        return NAMES

    def read_videos(self, video_ids):
        return self.reads or [
            {"video_id": video_id, "status": "ok", "events": [event("in", "egg")]}
            for video_id in video_ids
        ]

    def discard_videos(self, video_ids):
        self.discarded.extend(video_ids)

    def map_scanned_items(self, items):
        return map_names(items)


def run(tools, video_ids=("v1", "v2"), consent="video-gemini-v1"):
    graph = build_graph("stock_video", tools, checkpointer=InMemorySaver())
    return graph.invoke(
        {
            "job_id": "j",
            "household_id": "h",
            "graph": "stock_video",
            "video_ids": list(video_ids),
            "video_consent_version": consent,
        },
        {"configurable": {"thread_id": "j"}},
    )


def test_registry_and_suggestions_for_the_parent():
    assert GRAPH_BUILDERS["stock_video"] is build_stock_video_graph
    result = run(Tools())["result"]
    assert result["status"] == "ok" and result["basis"] == BASIS
    assert [row["status"] for row in result["videos"]] == ["ok", "ok"]
    assert result["items"][0]["ingredient_id"] == "egg"


def test_without_consent_nothing_is_read_and_originals_are_deleted():
    tools = Tools(consent=False)
    result = run(tools)["result"]
    assert result == {"status": "unavailable", "reason": "vision_unavailable"}
    assert tools.discarded == ["v1", "v2"]


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["vision_unavailable", "too_long"], ("unavailable", "vision_unavailable")),
        (["insufficient_frames", "too_long"], ("retake", "unreadable")),
    ],
)
def test_no_readable_video_ends_without_suggestions(statuses, expected):
    reads = [
        {"video_id": f"v{index}", "status": status, "events": []}
        for index, status in enumerate(statuses)
    ]
    result = run(Tools(reads=reads))["result"]
    assert (result["status"], result["reason"]) == expected
    assert "items" not in result


def test_video_ids_must_be_one_to_five():
    with pytest.raises(ValueError):
        run(Tools(), video_ids=())


def test_old_job_without_video_consent_is_discarded_without_reading():
    tools = Tools()
    result = run(tools, consent=None)["result"]
    assert result["status"] == "unavailable"
    assert tools.discarded == ["v1", "v2"]
