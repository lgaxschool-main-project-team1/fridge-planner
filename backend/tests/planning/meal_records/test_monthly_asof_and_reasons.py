"""R3 #89 follow-up: a month in progress and why next-month menus can be empty."""

from datetime import date, timedelta

from conftest import base_conditions
from planning_helpers import confirmed_conditions

from app.planning.meal_records import build_meal_record, monthly_report
from app.planning.menu_tools import R3MenuTools

ARGS = {"household_id": "h1", "child_id": "c1", "school_source_id": None}


def dinners(start, days):
    return [
        build_meal_record(
            household_id="h1",
            child_id="c1",
            meal_date=start + timedelta(days=offset),
            plan_id=f"plan-{offset}",
            ate=True,
            food_groups=["채소"],
        )
        for offset in range(days)
    ]


def test_month_in_progress_counts_only_through_today():
    start = date(2026, 11, 1)
    report = monthly_report(start, [], dinners(start, 27), **ARGS, as_of=date(2026, 11, 27))
    dinner = report["summary"]["dinner"]
    assert (report["end_date"], report["complete"]) == ("2026-11-27", False)
    assert dinner["confirmed_meals"] == 27
    # Before: 28~30 were counted as unrecorded days.
    assert dinner["unrecorded_days"] == 0
    assert report["weeks"][-1]["end_date"] == "2026-11-27"


def test_finished_month_is_unchanged_by_as_of():
    start = date(2026, 10, 1)
    records = dinners(start, 31)
    full = monthly_report(start, [], records, **ARGS)
    later = monthly_report(start, [], records, **ARGS, as_of=date(2026, 11, 27))
    assert full == later
    assert (full["end_date"], full["complete"]) == ("2026-10-31", True)


def test_future_month_counts_nothing():
    report = monthly_report(date(2026, 12, 1), [], [], **ARGS, as_of=date(2026, 11, 27))
    assert (report["end_date"], report["complete"], report["weeks"]) == (None, False, [])
    assert report["summary"]["dinner"]["unrecorded_days"] == 0


def summary():
    return monthly_report(date(2026, 10, 1), [], [], **ARGS)["summary"]


def test_next_month_plan_offers_menus(verified_catalog):
    plan = R3MenuTools(verified_catalog).next_month_menu_plan(
        confirmed_conditions(verified_catalog), summary()
    )
    assert plan["status"] == "ok"
    assert [row["menu_id"] for row in plan["menus"]] == ["C001"]
    assert plan["reviewed_menus"] == 1


def test_label_check_left_is_not_reported_as_no_menu(verified_catalog):
    # No confirmed labels: the parent only has to check them to get menus.
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(allergies=["땅콩"])  # labels are read for what the family avoids
    plan = tools.next_month_menu_plan(cond, summary())
    assert plan["menus"] == []
    assert plan["status"] == "needs_confirmation"
    assert plan["held"] == {"needs_confirmation": 1, "excluded": 0}
    assert tools.next_month_menu_plan(cond, summary())["menus"] == []


def test_known_allergy_excludes_every_menu(verified_catalog):
    conditions = confirmed_conditions(verified_catalog, allergies=["닭고기"])
    plan = R3MenuTools(verified_catalog).next_month_menu_plan(conditions, summary())
    assert (plan["status"], plan["held"]["excluded"]) == ("excluded", 1)


def test_no_reviewed_menu_and_unknown_allergy(seed, verified_catalog):
    assert R3MenuTools(seed).next_month_menu_plan(base_conditions(), summary())["status"] == (
        "no_reviewed_menu"
    )
    unknown = confirmed_conditions(verified_catalog, allergy_status="unknown")
    plan = R3MenuTools(verified_catalog).next_month_menu_plan(unknown, summary())
    assert (plan["status"], plan["menus"]) == ("allergy_unconfirmed", [])
