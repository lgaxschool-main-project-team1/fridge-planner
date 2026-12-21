"""Worker adapters for dinner planning and NEIS school meal registration."""

import json
import os
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

from pymysql.err import MySQLError

from app.db.connection import open_mysql
from app.db.households.challenge import read_challenge
from app.db.households.stock import read_stock
from app.db.label_declarations import read_label_context
from app.db.meal_records import (
    enqueue_meal_photo_cleanup,
    read_shared_taste_records,
    refresh_dinner_balance,
    save_meal_record,
)
from app.db.school_meals import enqueue_schedule_photo_cleanup, save_school_meals
from app.jobs.worker_claim import ClaimedJob
from app.planning.catalog import Catalog, load_catalog, load_dinner_catalog, same_food
from app.planning.meal_records import challenge_success_rates
from app.planning.menu_tools import R3MenuTools
from app.planning.school_meal import build_school_meal
from app.tools.alternative_agents_ai import OpenAIAlternativeAgents
from app.tools.errors import PlateCleanupNotQueued
from app.tools.fridge_supervisor_ai import OpenAIFridgeSupervisor
from app.tools.images.fridge import FridgePhotoTools
from app.tools.images.plate_photo import PlatePhotoTools
from app.tools.images.schedule import SchedulePhotoTools
from app.tools.menu_context import build_menu_context
from app.tools.menu_planner_ai import OpenAIMenuPlanner
from app.tools.monthly_report_demo import load_demo_report
from app.tools.school_meal_fallback import fetch_neis_meals_with_fallback
from app.tools.stock_scan_names import map_scanned_items
from app.tools.stock_video import StockVideoReader

ToolsBuilder = Callable[[ClaimedJob], Any]


def create_tools_factory(
    *,
    dinner_plan: ToolsBuilder,
    school_meal: ToolsBuilder,
    meal_record: ToolsBuilder | None = None,
    monthly_report: ToolsBuilder | None = None,
    stock_scan: ToolsBuilder | None = None,
    stock_video: ToolsBuilder | None = None,
) -> ToolsBuilder:
    builders = {"dinner_plan": dinner_plan, "school_meal": school_meal}
    if meal_record is not None:
        builders["meal_record"] = meal_record

    if monthly_report is not None:
        builders["monthly_report"] = monthly_report
    if stock_scan is not None:
        builders["stock_scan"] = stock_scan
    if stock_video is not None:
        builders["stock_video"] = stock_video

    def select_tools(job: ClaimedJob) -> Any:
        builder = builders.get(job.graph)
        if builder is None:
            raise ValueError(f"No tool adapter registered for graph: {job.graph}")
        return builder(job)

    return select_tools


class DinnerPlanTools(R3MenuTools):
    """Use real rules and consent-filtered data for dinner planning."""

    def __init__(self, job: ClaimedJob, catalog: Catalog):
        super().__init__(catalog)
        self.household_id = job.household_id
        self.job_id = job.job_id
        self.skip_challenge_today = job.request_payload.get("skip_challenge_today") is True
        self.fridge_photos = FridgePhotoTools(job.household_id)
        # A6 supervisor agent (#328): None keeps the rules; on only with ONEEAT_SUPERVISOR_AI=on.
        self.fridge_supervisor = OpenAIFridgeSupervisor.from_env()
        # A3 planning agent (#328): on only with ONEEAT_PLANNER_AI=on.
        self.menu_planner = OpenAIMenuPlanner.from_env()
        # A7 supervisor/planning/shopping agents (#328): on only with ONEEAT_A7_AI=on.
        self.alternative_agents = OpenAIAlternativeAgents.from_env()

    def _require_household(self, household_id: str) -> None:
        if household_id != self.household_id:
            raise ValueError("Tool household does not match the claimed job")

    def load_household_stock(self, ingredient_ids: list[str]) -> dict[str, Any]:
        """Supply registered stock hints to A5 for the claimed household."""
        try:
            with open_mysql() as connection:
                entries = read_stock(connection, self.household_id)
        except (MySQLError, OSError, KeyError, ValueError):
            return {"stock_status": "unavailable", "items": {}}
        now = datetime.now(UTC)
        # The parent's own row for an ID first, else a row for the same food (달걀 for 계란).
        own = {entry.ingredient_id: entry for entry in entries}
        same: dict[str, Any] = {}
        for entry in sorted(entries, key=lambda e: e.checked_at):
            same[same_food(entry.ingredient_id)] = entry
        found = {i: own.get(i) or same.get(same_food(i)) for i in ingredient_ids}
        return {
            "stock_status": "ok" if entries else "empty",
            "items": {
                ingredient_id: {
                    "state": entry.state_at(now),
                    "present": entry.present,
                    "checked_at": entry.checked_at.isoformat(),
                    "origin": entry.origin,
                    **(
                        {"quantity": float(entry.quantity), "quantity_unit": entry.quantity_unit}
                        if entry.quantity is not None
                        else {}
                    ),
                }
                for ingredient_id, entry in found.items()
                if entry is not None
            },
        }

    def load_ranking_stock(self) -> list[dict[str, Any]] | None:
        """A2~A3 (#329·#351): recent parent-confirmed stock for ``rank_menus(stock=...)``.

        Off unless ``ONEEAT_STOCK_RANKING=on``. Only parent-confirmed ``recent`` rows count
        (the same 24-hour rule as A5); stale or estimated rows are unknown, not "없음".
        A store error returns ``None`` so recommendation runs as without stock.
        """
        if os.environ.get("ONEEAT_STOCK_RANKING", "").strip().lower() != "on":
            return None
        try:
            with open_mysql() as connection:
                entries = read_stock(connection, self.household_id)
        except (MySQLError, OSError, KeyError, ValueError):
            return None
        now = datetime.now(UTC)
        return [
            {"ingredient_id": entry.ingredient_id, "present": entry.present}
            for entry in entries
            if entry.origin == "parent" and entry.state_at(now) == "recent"
        ]

    def load_challenge_success(self) -> list[dict[str, Any]]:
        """A1 (#309): tasting rates of all consenting households for ``rank_menus``.

        Only the aggregate leaves here. A store error returns no rates, so the
        recommendation runs as without them.
        """
        try:
            with open_mysql() as connection:
                return challenge_success_rates(read_shared_taste_records(connection))
        except (MySQLError, OSError, KeyError, ValueError):
            return []

    def load_menu_context(self, household_id: str, meal_date: str) -> dict[str, Any]:
        self._require_household(household_id)
        context = build_menu_context(
            self.household_id,
            meal_date,
            conditions={},
            include_challenge=True,
        )
        if self.skip_challenge_today:
            context = {**context, "preferences": {"skip_challenge_today": True}}
        return context

    build_school_meal = staticmethod(build_school_meal)

    def can_offer_sides(self) -> bool:
        if os.getenv("ONEEAT_SIDE_BASKET", "off") != "on" or not callable(
            getattr(self, "recommend_sides", None)
        ):
            return False
        courses = {
            (combo.get("menu_class") or {}).get("course")
            for combo in self.catalog.published(("verified",))
        }
        return {"main", "side"} <= courses

    def side_menu_choices(
        self, conditions: dict[str, Any], main_id: str, *, favorite_menu_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Offer only versions the existing approval Tool can verify."""
        recommend = getattr(self, "recommend_sides", None)
        if os.getenv("ONEEAT_SIDE_BASKET", "off") != "on" or not callable(recommend):
            return []
        result = recommend(
            conditions,
            main_id,
            favorite_menu_ids=favorite_menu_ids,
            rejected_menu_ids=[
                combo["combo_id"] for combo in self.catalog.published(("candidate", "testing"))
            ],
        )
        choices = []
        seen = {main_id}
        for place in ("soup", "vegetable", "kimchi"):
            for item in result["options"].get(place, ()):
                menu_id, version = item["menu_id"], item["version"]
                if menu_id in seen or self._current_combo(menu_id, version) is None:
                    continue
                detail = self.reviewed_menu_detail(conditions, menu_id)
                if detail is None or detail["version"] != version:
                    continue
                ingredients = [
                    {key: row[key] for key in ("ingredient_id", "name", "pantry")}
                    for row in detail["ingredients"]
                ]
                choices.append(
                    {
                        "menu_id": menu_id,
                        "version": version,
                        "name": detail["name"],
                        "place": place,
                        "ingredients": ingredients,
                    }
                )
                seen.add(menu_id)
        return choices

    def check_photo_quality(self, image_id: str) -> dict[str, Any]:
        return self.fridge_photos.check_photo_quality(image_id)

    def recognize_ingredients(self, image_id: str, required: list[dict]) -> dict[str, Any]:
        return self.fridge_photos.recognize_ingredients(image_id, required)

    def load_label_context(
        self, household_id: str, ingredient_ids: list[str], *, profile_version: int | None = None
    ) -> dict[str, Any]:
        """A8·A9 (#400): per-job family product IDs and the parent's label declarations.

        There is no product data in operation, so each ingredient gets a product ID
        for this job and the current profile version. A store error keeps the old
        empty context: the label check then stays unanswerable and the plan holds.
        """
        self._require_household(household_id)
        try:
            if profile_version is None:
                raise ValueError("Profile snapshot version is missing")
            with open_mysql() as connection:
                return read_label_context(
                    connection,
                    household_id=household_id,
                    job_id=self.job_id,
                    ingredient_ids=ingredient_ids,
                    profile_version=profile_version,
                )
        except (MySQLError, OSError, KeyError, ValueError):
            return {"current_product_ids": {}, "product_facts": {}, "label_proofs": {}}

    def load_substitute_candidates(self, household_id: str, meal_date: str) -> dict[str, Any]:
        self._require_household(household_id)
        return {"partner_display": False, "candidates": []}

    def load_product_facts(self, household_id: str, product_id: str) -> None:
        self._require_household(household_id)


class SchoolMealTools:
    """Use real NEIS, storage and document-aware inspection for a school-meal job."""

    def __init__(self, job: ClaimedJob):
        self.job = job
        self.schedule_photos = SchedulePhotoTools(job.household_id)

    def fetch_neis_meals(self, source_id: str, start: str, end: str) -> dict[str, Any]:
        return fetch_neis_meals_with_fallback(
            source_id, start, end, household_id=self.job.household_id
        )

    def save_school_meals(
        self,
        source_id: str,
        rows: list[dict[str, Any]],
        job_id: str,
        *,
        cleanup_image_ids: list[str] | None = None,
    ) -> int:
        if job_id != self.job.job_id:
            raise ValueError("Tool job ID does not match the claimed job")
        return save_school_meals(source_id, rows, job_id, cleanup_image_ids=cleanup_image_ids)

    def check_schedule_quality(self, image_id: str) -> dict[str, Any]:
        return self.schedule_photos.check(image_id)

    def recognize_schedule(self, image_id: str) -> dict[str, Any]:
        return self.schedule_photos.recognize(image_id)

    def enqueue_schedule_photo_cleanup(self, image_ids: list[str]) -> None:
        enqueue_schedule_photo_cleanup(self.job.job_id, self.job.household_id, image_ids)


class MealRecordTools:
    """Record a child dinner and adapt the optional plate photograph tools."""

    def __init__(self, job: ClaimedJob):
        self.job = job
        vegetable = job.request_payload.get("plan", {}).get("challenge_vegetable")
        self.plate_photos = PlatePhotoTools(
            job.household_id, vegetable if isinstance(vegetable, str) else None
        )

    def save_meal_record(
        self,
        record: dict[str, Any],
        job_id: str,
        *,
        photo_cleanup: dict[str, dict[str, float] | None] | None = None,
        rejected_photo_ids: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        if (
            job_id != self.job.job_id
            or record["household_id"] != self.job.household_id
            or record["child_id"] != self.job.request_payload["child_id"]
        ):
            raise ValueError("Meal record does not belong to the claimed job")
        return save_meal_record(
            record, job_id, photo_cleanup=photo_cleanup, rejected_photo_ids=rejected_photo_ids
        )

    refresh_balance = staticmethod(refresh_dinner_balance)

    def load_current_challenge(self, meal_date: str) -> dict[str, Any] | None:
        """Challenge running on ``meal_date`` for a plan approved before it began (#452).

        ``None`` when the parent chose "오늘은 도전 쉬기" for the dinner job that made
        this plan (#233): that choice is kept even though the plan does not record it.
        """
        plan_id = (self.job.request_payload.get("plan") or {}).get("plan_id")
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT j.request_payload FROM dinner_plan AS p
                JOIN agent_job AS j ON j.id = p.source_job_id
                WHERE p.id = %s AND p.household_id = %s
                """,
                (plan_id, self.job.household_id),
            )
            row = cursor.fetchone()
            current = read_challenge(cursor, self.job.household_id)
        source = json.loads(row[0]) if row and row[0] else None
        if not isinstance(source, dict) or source.get("skip_challenge_today") is True:
            return None
        if current is None or current["start_date"] > meal_date:
            return None
        item = next(
            (
                i
                for i in _dinner_catalog().ingredients.values()
                if i.get("challenge") is True and i["name"] == current["vegetable"]
            ),
            None,
        )
        if item is None:
            return None
        return {"vegetable": current["vegetable"], "ingredient_id": item["ingredient_id"]}

    def check_plate_photo(self, image_id: str) -> dict[str, Any]:
        return self.plate_photos.check_plate_photo(image_id)

    def read_plate_state(self, image_id: str, menu_name: str) -> dict[str, Any]:
        return self.plate_photos.read_plate_state(image_id)

    def enqueue_rejected_plate_cleanup(self, image_id: str) -> dict[str, Any]:
        self.plate_photos.require_rejected(image_id)
        try:
            with open_mysql() as connection, closing(connection.cursor()) as cursor:
                connection.begin()
                queued = enqueue_meal_photo_cleanup(
                    cursor,
                    job_id=self.job.job_id,
                    household_id=self.job.household_id,
                    image_id=image_id,
                    crop=None,
                    rejected=True,
                )
                connection.commit()
        except (MySQLError, OSError, ValueError, KeyError):
            raise PlateCleanupNotQueued("Rejected plate cleanup could not be queued") from None
        if not queued:
            return {"image_id": image_id, "status": "skipped"}
        return {"image_id": image_id, "status": "queued"}


@lru_cache(maxsize=1)
def _dinner_catalog() -> Catalog:
    # ONEEAT_DINNER_REVIEWED_MENUS=on also loads converted recipes (read once per process).
    return load_dinner_catalog()


def _dinner_tools(job: ClaimedJob) -> DinnerPlanTools:
    return DinnerPlanTools(job, _dinner_catalog())


class MonthlyReportTools(R3MenuTools):
    def __init__(self, job: ClaimedJob):
        super().__init__(_dinner_catalog())
        self.job = job

    def load_report_data(self, household_id: str, child_id: str, month: str) -> dict:
        if (
            household_id != self.job.household_id
            or child_id != self.job.request_payload["child_id"]
            or month != self.job.request_payload["month"]
        ):
            raise ValueError("Report request does not match the claimed job")
        return load_demo_report(household_id, child_id, month)


@lru_cache(maxsize=1)
def _stock_names() -> dict[str, str]:
    """Seed dictionary, searched first for a photo or video name (#352)."""
    # The seed catalog, not the dinner one: with ONEEAT_DINNER_REVIEWED_MENUS=on the
    # dinner catalog adds converted names and a photo name would match several (#375).
    return {
        ingredient_id: item["name"] for ingredient_id, item in load_catalog().ingredients.items()
    }


@lru_cache(maxsize=1)
def _extra_stock_names() -> dict[str, str]:
    """Imported ingredients the stock API also accepts (``PUT /stock/{id}``).

    Used only when the seed has no exact match, so a plainly read name such as
    "마늘" is offered as read. The parent still confirms every row before saving,
    and allergen checks run on menu ingredients, not on stock rows.
    """
    seed = _stock_names()
    return {
        ingredient_id: item["name"]
        for ingredient_id, item in load_catalog(include_imported=True).ingredients.items()
        if ingredient_id not in seed
    }


class StockScanTools:
    """Stock scan (#329): fridge photo checks, Vision name list and catalog mapping."""

    def __init__(self, job: ClaimedJob):
        if job.request_payload.get("image_id") is None:
            raise ValueError("Stock scan job needs an image_id")
        self.photos = FridgePhotoTools(job.household_id)

    def check_photo_quality(self, image_id: str) -> dict:
        return self.photos.check_photo_quality(image_id)

    def list_visible_ingredients(self, image_id: str) -> dict:
        return self.photos.list_visible_ingredients(image_id)

    def map_scanned_items(self, items: list[dict]) -> dict[str, list[dict]]:
        return map_scanned_items(items, _stock_names(), _extra_stock_names())


class StockVideoTools:
    """Stock video (#125 (가)): consent, private videos, the video agent, name mapping."""

    def __init__(self, job: ClaimedJob):
        if not job.request_payload.get("video_ids"):
            raise ValueError("Stock video job needs video_ids")
        self.reader = StockVideoReader(job.household_id)

    def consent_ok(self) -> bool:
        return self.reader.consent_ok()

    def stock_names(self) -> dict[str, str]:
        return _stock_names()

    def stock_snapshot(self):
        return self.reader.stock_snapshot()

    def read_videos(self, video_ids: list[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        try:
            inventory = self.reader.inventory(_stock_names())
            for video_id in video_ids:
                read = self.reader.read(video_id, inventory)
                rows.append({"video_id": video_id, **read})
        finally:
            # An unexpected error ends the job, so the videos not read yet are deleted here.
            if len(rows) < len(video_ids):
                self.reader.discard(video_ids[len(rows) :])
        return rows

    def discard_videos(self, video_ids: list[str]) -> None:
        self.reader.discard(video_ids)

    def map_scanned_items(self, items: list[dict]) -> dict[str, list[dict]]:
        return map_scanned_items(items, _stock_names(), _extra_stock_names())


def tools_for_job(job: ClaimedJob) -> Any:
    """Entry point for ONEEAT_DINNER_TOOLS_FACTORY in integration environments."""
    UUID(job.household_id)
    return _select_tools(job)


_select_tools = create_tools_factory(
    dinner_plan=_dinner_tools,
    school_meal=SchoolMealTools,
    meal_record=MealRecordTools,
    monthly_report=MonthlyReportTools,
    stock_scan=StockScanTools,
    stock_video=StockVideoTools,
)
