"""Fridge video stock import (#125 (가), R6 2026-12-15): phone videos -> presence suggestions.

LG fridge camera proposal: a camera on the fridge would send each in/out clip by itself.
Until then the parent picks a few short phone videos in the 냉장고 tab ("냉장고 영상
가져오기"). The job only suggests; the household stock changes when the parent saves each
ingredient with the existing ``PUT /stock/{ingredient_id}``.

Order (CLAUDE.md photo rules, video form): OpenCV quality -> face check (a frame with a
detected face is never sent) -> Vision (Gemini, video) -> JSON validation -> catalog
mapping -> parent confirmation in the app. The original video is deleted after the read.
Presence first. A whole count of 개 that the agent counted cleanly (every unit visible, no
review reason but ``large_count``, at most ``MAX_VIDEO_COUNT``) is added up per ingredient
across the videos, and the Tool turns it into a suggested total from the counted stock
(#125, R5 2026-12-17).
The parent still saves every number. Grams, freshness and expiry are never judged.
"""

import logging
import os
import re
import tempfile
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from pymysql.err import MySQLError

from app.db.connection import open_mysql
from app.db.households.consents import read_current_consent
from app.db.households.stock import read_stock
from app.tools import fridge_video_inventory_agent as agent
from app.tools.images.storage import photo_s3_client

logger = logging.getLogger(__name__)

BASIS = "video_suggestion"  # screen: "영상에서 넣고 꺼낸 재료 · 맞는지 확인해 주세요"
MAX_VIDEOS = 5
MAX_VIDEO_BYTES = agent.MAX_FILE_BYTES
_ID = re.compile(r"^[a-z0-9_]{1,40}$")
# Over the agent's MAX_AUTO_COUNT (12) a count up to a 30-egg tray is shown for reference
# only (``count_check``): no total is suggested and the parent counts the stock, because the
# model sometimes answers the tray size 30 instead of the eggs present (2026-12-09: 30 twice,
# 25 once; 2026-12-17: 25 of 25 twice; R5 #445 review 2026-12-17).
MAX_VIDEO_COUNT = 30
# Presence is held back only for these. Quantity reasons only drop the count (``_clean_count``).
_PRESENCE_REVIEW = {
    "unknown_ingredient_id",
    "time_out_of_range",
    "container_contents_unidentified",
    "invalid_container_observation",
}


def video_object_key(household_id: str, video_id: str) -> str:
    """Private object key. The household is part of the key, so a job reads only its own."""
    return f"stock-videos/{UUID(household_id)}/{UUID(video_id)}.mp4"


def _clean_count(event: Mapping[str, Any]) -> int | None:
    """Whole 개 the agent counted with every unit visible and no review reason, else None.

    ``large_count`` (over ``MAX_AUTO_COUNT``) alone is accepted up to ``MAX_VIDEO_COUNT``;
    the item then carries ``count_check`` and no suggested total.
    """
    quantity = event.get("quantity")
    if (
        set(event.get("review_reasons") or ()) - {"large_count"}
        or event.get("quantity_source") != "counted"
        or event.get("unit") != "개"
        or not isinstance(quantity, int | float)
        or isinstance(quantity, bool)
        or quantity != int(quantity)
        or not 0 <= quantity <= MAX_VIDEO_COUNT
    ):
        return None
    # A matched return is one ``out`` of the net amount used. Its all_units_visible is the
    # returned movement's; a partial count on either movement already left a review reason.
    if "return_observations" not in event and event.get("all_units_visible") is not True:
        return None
    return int(quantity)


def _count_fields(row: Mapping[str, Any], base: int | None, known: bool) -> dict[str, Any]:
    """``counted`` (sum per direction), ``suggested_quantity`` (Tool math, 개), ``count_check``."""
    if row["count_unclear"] or (row["counted"]["in"] == 0 and row["counted"]["out"] == 0):
        return {"counted": None, "suggested_quantity": None, "count_check": False}
    total = None
    if known and base is not None and not row["large"]:
        total = base + row["counted"]["in"] - row["counted"]["out"]
    return {
        "counted": dict(row["counted"]),
        # Nothing left (or more taken than stored) and a large count are the parent's call.
        "suggested_quantity": total if total is not None and total > 0 else None,
        "count_check": row["large"],
    }


def suggest_presence(
    videos: Iterable[list[dict[str, Any]]],
    names: Mapping[str, str],
    map_names: Callable[[list[dict[str, Any]]], dict[str, list[dict]]],
    counts: Mapping[str, int | None] | None = None,
    versions: Mapping[str, int] | None = None,
) -> dict[str, list[dict]]:
    """Merge validated events of the videos in upload order into presence suggestions.

    ``in`` -> "있어요" suggested. ``out`` -> asked without a default (one taken out does not
    mean none is left). The last movement of an ingredient wins for the direction, while
    clean counts are added up over every movement. Uncertain direction, unidentified items
    and names outside the dictionary go to parent review.

    ``counts`` is the current stock in 개 (``StockSnapshot.counts``): an id with
    ``None`` is in stock without a count, a missing id is not in stock. ``None`` means the
    stock could not be read, so no total is suggested.

    ``versions`` is the stock row version each suggestion was computed against
    (``StockSnapshot.versions`` from the same read, 0 = no row). Each item carries it as
    ``stock_version`` so the app can tell a stale result (the parent saved that ingredient
    after the read) and then pre-fills neither the answer nor the count. Unreadable stock
    (``None``) leaves the key out, which the app treats as stale too.
    """
    last: dict[str, dict[str, Any]] = {}
    review: list[dict[str, Any]] = []
    unknown_names: list[dict[str, Any]] = []
    order = 0
    for index, events in enumerate(videos):
        for event in events:
            order += 1
            if not event.get("is_food") and not event.get("contents_unidentified"):
                continue
            reasons = _PRESENCE_REVIEW.intersection(event.get("review_reasons") or ())
            name = event.get("new_item_name")
            if event.get("contents_unidentified") or reasons:
                review.append({"name": name, "reason": "unidentified", "video_index": index})
                continue
            if event["direction"] == "uncertain":
                review.append({"name": name, "reason": "direction_uncertain", "video_index": index})
                continue
            ingredient_id = event.get("ingredient_id")
            if ingredient_id is None:
                if not name:
                    review.append({"name": None, "reason": "unidentified", "video_index": index})
                    continue
                unknown_names.append(
                    {
                        "name": name,
                        "direction": event["direction"],
                        "o": order,
                        "video_index": index,
                        "count": _clean_count(event),
                    }
                )
                continue
            _move(last, ingredient_id, event["direction"], order, _clean_count(event))
            last[ingredient_id].setdefault("name", names.get(ingredient_id, ingredient_id))
    unmatched: list[dict[str, Any]] = []
    if unknown_names:
        mapped = map_names([{"name": row["name"], "status": "confirmed"} for row in unknown_names])
        by_seen = {row["seen_as"]: row for row in mapped["recognized"]}
        for row in unknown_names:
            hit = by_seen.get(row["name"])
            if hit is None:
                continue
            _move(last, hit["ingredient_id"], row["direction"], row["o"], row["count"])
            last[hit["ingredient_id"]]["name"] = hit["name"]
        unmatched = mapped["unmatched"]
    items = [
        {
            "ingredient_id": ingredient_id,
            "name": row["name"],
            "direction": row["direction"],
            "suggested_present": True if row["direction"] == "in" else None,
            **_count_fields(
                row,
                (counts or {}).get(ingredient_id, 0),
                counts is not None,
            ),
            **({} if versions is None else {"stock_version": versions.get(ingredient_id, 0)}),
        }
        for ingredient_id, row in sorted(last.items(), key=lambda pair: pair[1]["o"])
    ]
    return {"items": items, "review": review, "unmatched": unmatched}


def _move(
    last: dict[str, dict[str, Any]], ingredient_id: str, direction: str, order: int, count
) -> None:
    """Record one movement: the latest sets the direction, every clean count is summed."""
    row = last.setdefault(
        ingredient_id,
        {"o": -1, "counted": {"in": 0, "out": 0}, "count_unclear": False, "large": False},
    )
    if order > row["o"]:
        row["direction"], row["o"] = direction, order
    if count is None:
        row["count_unclear"] = True
    else:
        row["counted"][direction] += count
        row["large"] = row["large"] or count > agent.MAX_AUTO_COUNT


@dataclass(frozen=True)
class StockSnapshot:
    """``counts``: present stock -> whole 개 the parent saved, or None when no count is known.
    ``versions``: every stock row's version, "없어요" rows included."""

    counts: dict[str, int | None]
    versions: dict[str, int]


def _stock_counts(entries) -> dict[str, int | None]:
    """Grams and estimated amounts (recipe deduction) are not a base for a counted total."""
    counts: dict[str, int | None] = {}
    for entry in entries:
        if not entry.present:
            continue
        exact = (
            entry.quantity is not None
            and entry.quantity_unit == "개"
            and entry.quantity == entry.quantity.to_integral_value()
            # The flag, not the screen state: re-confirming "있어요" without an amount
            # refreshes checked_at but keeps the recipe-deducted estimate.
            and not entry.quantity_estimated
        )
        counts[entry.ingredient_id] = int(entry.quantity) if exact else None
    return counts


VIDEO_CONSENT_VERSION = "video-gemini-v1"


class StockVideoReader:
    """Worker side: consent, private download, the existing video agent, then deletion."""

    def __init__(self, household_id: str):
        self.household_id = str(UUID(household_id))
        self.bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
        self.model = os.environ.get("ONEEAT_VIDEO_MODEL", "").strip() or agent.DEFAULT_MODEL
        self.policy_version = os.environ.get("ONEEAT_FRIDGE_VISION_POLICY_VERSION", "").strip()
        self.api_key = _read_key(os.environ.get("ONEEAT_VIDEO_KEY_FILE", ""))

    def consent_ok(self) -> bool:
        if not all((self.bucket, self.api_key, self.policy_version)):
            return False
        try:
            with open_mysql() as connection, closing(connection.cursor()) as cursor:
                consent = read_current_consent(cursor, self.household_id)
        except (MySQLError, OSError, ValueError, KeyError):
            return False
        return bool(consent.choices.service_use) and consent.policy_version == self.policy_version

    def inventory(self, names: Mapping[str, str]) -> agent.Inventory:
        """Stock names for the model prompt (presence only: quantity 1 if present, else 0)."""
        try:
            with open_mysql() as connection:
                entries = read_stock(connection, self.household_id)
        except (MySQLError, OSError, KeyError, ValueError):
            entries = []
        items = [
            agent.InventoryItem(
                ingredient_id=entry.ingredient_id,
                name=names[entry.ingredient_id][:40],
                quantity=1 if entry.present else 0,
                unit="개",
            )
            for entry in entries
            if _ID.match(entry.ingredient_id) and names.get(entry.ingredient_id)
        ]
        return agent.Inventory(items=items[:200])

    def stock_snapshot(self) -> StockSnapshot | None:
        """Counts and versions from ONE ``read_stock`` call; ``None`` when it cannot be read.

        One read so a parent save between two reads can never pair an old count with a new
        version (R2 #445 review): the app trusts a pre-filled count only when the version matches.
        """
        try:
            with open_mysql() as connection:
                entries = read_stock(connection, self.household_id)
        except (MySQLError, OSError, KeyError, ValueError):
            return None
        return StockSnapshot(
            counts=_stock_counts(entries),
            versions={entry.ingredient_id: int(entry.version) for entry in entries},
        )

    def discard(self, video_ids: list[str]) -> None:
        client = photo_s3_client()
        for video_id in video_ids:
            try:
                client.delete_object(
                    Bucket=self.bucket, Key=video_object_key(self.household_id, video_id)
                )
            except (BotoCoreError, ClientError, OSError, ValueError):
                logger.warning("stock video original could not be deleted video_id=%s", video_id)

    def read(self, video_id: str, inventory: agent.Inventory) -> dict[str, Any]:
        """``{"status", "events"}``. The stored original is deleted whatever the outcome."""
        try:
            key = video_object_key(self.household_id, video_id)
        except ValueError:
            return {"status": "video_unavailable", "events": []}
        client = photo_s3_client()
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "clip.mp4"
                try:
                    body = client.get_object(Bucket=self.bucket, Key=key)["Body"]
                    with closing(body):
                        data = body.read(MAX_VIDEO_BYTES + 1)
                except (BotoCoreError, ClientError, OSError):
                    return {"status": "video_unavailable", "events": []}
                if len(data) > MAX_VIDEO_BYTES:
                    return {"status": "too_large", "events": []}
                path.write_bytes(data)
                try:
                    report = agent.analyze_video(
                        path, inventory, model=self.model, api_key=self.api_key
                    )
                except ValueError as error:
                    too_long = "30 seconds" in str(error)
                    return {"status": "too_long" if too_long else "unreadable", "events": []}
                return {"status": report["status"], "events": report.get("events") or []}
        finally:
            try:
                client.delete_object(Bucket=self.bucket, Key=key)
            except (BotoCoreError, ClientError, OSError):
                logger.warning("stock video original could not be deleted video_id=%s", video_id)


def _read_key(path: str) -> str | None:
    if not path:
        return None
    try:
        key = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    # An OpenAI-style key must never be sent to Google.
    return key if key and not key.startswith("sk-") else None
