"""Fridge video stock import (#125 (가), R6 2026-12-15): phone videos -> presence suggestions.

LG fridge camera proposal: a camera on the fridge would send each in/out clip by itself.
Until then the parent picks a few short phone videos in the 냉장고 tab ("냉장고 영상
가져오기"). The job only suggests; the household stock changes when the parent saves each
ingredient with the existing ``PUT /stock/{ingredient_id}``.

Order (CLAUDE.md photo rules, video form): OpenCV quality -> face check (a frame with a
detected face is never sent) -> Vision (Gemini, video) -> JSON validation -> catalog
mapping -> parent confirmation in the app. The original video is deleted after the read.
Presence only: no quantity, freshness or expiry is judged or shown.
"""

import logging
import os
import re
import tempfile
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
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
# Quantity rules of the local experiment do not matter for presence; these do.
_PRESENCE_REVIEW = {
    "unknown_ingredient_id",
    "time_out_of_range",
    "container_contents_unidentified",
    "invalid_container_observation",
}


def video_object_key(household_id: str, video_id: str) -> str:
    """Private object key. The household is part of the key, so a job reads only its own."""
    return f"stock-videos/{UUID(household_id)}/{UUID(video_id)}.mp4"


def suggest_presence(
    videos: Iterable[list[dict[str, Any]]],
    names: Mapping[str, str],
    map_names: Callable[[list[dict[str, Any]]], dict[str, list[dict]]],
) -> dict[str, list[dict]]:
    """Merge validated events of the videos in upload order into presence suggestions.

    ``in`` -> "있어요" suggested. ``out`` -> asked without a default (one taken out does not
    mean none is left). The last movement of an ingredient wins. Uncertain direction,
    unidentified items and names outside the dictionary go to parent review.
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
                    }
                )
                continue
            last[ingredient_id] = {
                "direction": event["direction"],
                "o": order,
                "name": names.get(ingredient_id, ingredient_id),
            }
    unmatched: list[dict[str, Any]] = []
    if unknown_names:
        mapped = map_names([{"name": row["name"], "status": "confirmed"} for row in unknown_names])
        by_seen = {row["seen_as"]: row for row in mapped["recognized"]}
        for row in unknown_names:
            hit = by_seen.get(row["name"])
            if hit is None:
                continue
            previous = last.get(hit["ingredient_id"])
            if previous is None or previous["o"] < row["o"]:
                last[hit["ingredient_id"]] = {
                    "direction": row["direction"],
                    "o": row["o"],
                    "name": hit["name"],
                }
        unmatched = mapped["unmatched"]
    items = [
        {
            "ingredient_id": ingredient_id,
            "name": row["name"],
            "direction": row["direction"],
            "suggested_present": True if row["direction"] == "in" else None,
        }
        for ingredient_id, row in sorted(last.items(), key=lambda pair: pair[1]["o"])
    ]
    return {"items": items, "review": review, "unmatched": unmatched}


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
