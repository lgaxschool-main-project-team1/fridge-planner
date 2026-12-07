"""Synthetic 30-day input pattern for Graph D. No real meals or allergies are read."""

from calendar import monthrange
from datetime import date
from typing import Any

from app.planning.meal_records import build_meal_record
from app.planning.school_meal import build_school_meal

DEMO_SOURCE = "demo:monthly-report"


def load_demo_report(household_id: str, child_id: str, month: str) -> dict[str, Any]:
    first = date.fromisoformat(f"{month}-01")
    lunches = []
    dinners = []
    for day in range(1, min(monthrange(first.year, first.month)[1], 30) + 1):
        meal_date = first.replace(day=day)
        if meal_date.weekday() < 5 and day % 7:
            lunch = {
                "source_id": DEMO_SOURCE,
                "meal": "lunch",
                "date": meal_date.isoformat(),
                "confirmed": True,
                "items": [{"menu": "쌀밥", "allergy_numbers": None}],
            }
            lunches.append(build_school_meal([lunch], source_id=DEMO_SOURCE, meal_date=meal_date))
        if day % 7:
            ate = None if day % 5 == 0 else day % 6 != 0
            dinners.append(
                build_meal_record(
                    household_id=household_id,
                    child_id=child_id,
                    meal_date=meal_date,
                    plan_id=f"demo:{meal_date.isoformat()}",
                    ate=ate,
                    vegetable="브로콜리",
                    tasted_knowingly=day % 2 == 0 if ate else None,
                    food_groups=("채소", "곡류"),
                )
            )
    return {
        "data_source": "mock",
        "school_source_id": DEMO_SOURCE,
        "school_meals": lunches,
        "dinners": dinners,
        "recent_menu_ids": [],
    }
