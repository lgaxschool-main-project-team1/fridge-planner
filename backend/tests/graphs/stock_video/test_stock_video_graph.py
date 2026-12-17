"""Stock video graph (#125 (가)): fridge videos -> in/out presence suggestions, no wait point."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import GRAPH_BUILDERS, build_graph
from app.graphs.stock_video import build_stock_video_graph
from app.tools.stock_video import BASIS, StockSnapshot, suggest_presence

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
    no_count = {"counted": None, "suggested_quantity": None, "count_check": False}
    assert merged["items"] == [
        {
            "ingredient_id": "onion",
            "name": "양파",
            "direction": "in",
            "suggested_present": True,
            **no_count,
        },
        {
            "ingredient_id": "egg",
            "name": "달걀",
            "direction": "out",
            "suggested_present": None,
            **no_count,
        },
    ]
    assert merged["review"] == merged["unmatched"] == []


def counted(direction, ingredient_id=None, quantity=2, **extra):
    extra.setdefault("unit", "개")
    extra.setdefault("all_units_visible", True)
    return event(direction, ingredient_id, quantity=quantity, quantity_source="counted", **extra)


def only(merged, ingredient_id="egg"):
    (item,) = [row for row in merged["items"] if row["ingredient_id"] == ingredient_id]
    return item["direction"], item["counted"], item["suggested_quantity"]


def test_clean_counts_add_up_across_videos_and_the_tool_suggests_the_total():
    merged = suggest_presence(
        [[counted("in", "egg", 6)], [counted("out", "egg", 2, t=3)]],
        NAMES,
        map_names,
        {"egg": 3},
    )
    # The last movement sets the direction; the counts of both are kept (3 + 6 - 2).
    assert only(merged) == ("out", {"in": 6, "out": 2}, 7)


def test_new_stock_starts_from_zero_and_a_mapped_name_counts_too():
    merged = suggest_presence(
        [[counted("in", "egg", 4), counted("in", name="두부", quantity=1, t=2)]],
        NAMES,
        map_names,
        {},
    )
    assert only(merged) == ("in", {"in": 4, "out": 0}, 4)
    assert only(merged, "tofu") == ("in", {"in": 1, "out": 0}, 1)


@pytest.mark.parametrize(
    "unclear",
    [
        {"all_units_visible": False},
        {"unit": "팩"},
        {"quantity": 1.5},
        {"quantity": 31, "review_reasons": ["large_count"]},
        {"quantity": 25, "review_reasons": ["large_count", "partial_count"]},
        {"review_reasons": ["possible_duplicate"]},
        {"quantity_source": "unknown", "quantity": None, "unit": None},
    ],
)
def test_an_unclear_count_drops_the_count_but_keeps_presence(unclear):
    second = {"t": 2, **unclear}
    source = second.pop("quantity_source", "counted")
    quantity = second.pop("quantity", 2)
    second.setdefault("unit", "개")
    second.setdefault("all_units_visible", True)
    merged = suggest_presence(
        [
            [
                counted("in", "egg", 6),
                event("in", "egg", quantity=quantity, quantity_source=source, **second),
            ]
        ],
        NAMES,
        map_names,
        {"egg": 3},
    )
    item = merged["items"][0]
    assert item["suggested_present"] is True
    assert (item["counted"], item["suggested_quantity"]) == (None, None)


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ({"egg": None}, None),  # in stock without a count: no base
        ({}, None),  # not in stock: a removal cannot be checked
        ({"egg": 2}, None),  # nothing would be left: the parent decides
        ({"egg": 5}, 3),
        (None, None),  # the stock could not be read
    ],
)
def test_a_removal_suggests_a_total_only_from_a_counted_stock(counts, expected):
    merged = suggest_presence([[counted("out", "egg", 2)]], NAMES, map_names, counts)
    assert only(merged) == ("out", {"in": 0, "out": 2}, expected)


def test_a_full_tray_up_to_30_is_shown_but_the_parent_counts_the_stock():
    merged = suggest_presence(
        [[counted("in", "egg", 25, review_reasons=["large_count"])]], NAMES, map_names, {}
    )
    # Reference only: the total stays empty for the parent (R5 #445 review).
    assert only(merged) == ("in", {"in": 25, "out": 0}, None)
    assert merged["items"][0]["count_check"] is True
    small = suggest_presence([[counted("in", "egg", 6)]], NAMES, map_names, {})
    assert small["items"][0]["count_check"] is False
    assert small["items"][0]["suggested_quantity"] == 6


def test_a_matched_return_counts_only_the_eggs_used():
    used = counted("out", "egg", 2, return_observations={"removed": {}, "returned": {}})
    used.pop("all_units_visible")
    merged = suggest_presence([[used]], NAMES, map_names, {"egg": 10})
    assert only(merged) == ("out", {"in": 0, "out": 2}, 8)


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

    def stock_snapshot(self):
        return StockSnapshot(counts={"egg": 3}, versions={"egg": 4})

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


def test_items_carry_the_stock_version_they_were_computed_against():
    merged = suggest_presence(
        [[counted("in", "egg", 2), counted("in", "tofu", 1)]],
        NAMES,
        map_names,
        {"egg": 10},
        {"egg": 7},
    )
    versions = {item["ingredient_id"]: item["stock_version"] for item in merged["items"]}
    # No row for tofu yet: 0, the same version the app sends for a first save.
    assert versions == {"egg": 7, "tofu": 0}
    unread = suggest_presence([[counted("in", "egg", 2)]], NAMES, map_names, None, None)
    assert "stock_version" not in unread["items"][0]
