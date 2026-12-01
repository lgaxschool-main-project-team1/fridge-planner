"""R6 review on PR #43: duplicate record keys and conflicting stored lunch must not stop work."""

from datetime import date

import pytest

from app.planning.meal_records import build_meal_record, monthly_report, weekly_balance
from app.planning.school_meal import build_school_meal

ARGS = {"household_id": "h1", "child_id": "c1", "school_source_id": "s"}
DAY = date(2026, 11, 2)


def dinner(plan_id: str, *, revision: int = 1, **kwargs):
    base = {"household_id": "h1", "child_id": "c1", "meal_date": DAY, "plan_id": plan_id}
    return build_meal_record(**base, revision=revision, **kwargs)


def lunch_row(items, **extra):
    row = {"source_id": "s", "date": DAY.isoformat(), "meal": "lunch", "confirmed": True}
    return {**row, "items": items, **extra}


# ---- 1. same record key, different content ---------------------------------------


def test_record_key_ignores_plan_so_a_plan_change_is_a_correction():
    before = dinner("plan-a", ate=None)
    after = dinner("plan-b", revision=2, ate=True, food_groups=["채소"])
    assert before["record_key"] == after["record_key"]
    assert (before["revision"], after["revision"]) == (1, 2)


def test_latest_revision_wins_instead_of_failing_the_whole_week():
    before = dinner("plan-a", ate=None)
    after = dinner(
        "plan-b",
        revision=2,
        ate=True,
        vegetable="브로콜리",
        tasted_knowingly=True,
        food_groups=["채소"],
    )
    for records in ([before, after], [after, before]):  # input order must not matter
        week = weekly_balance(DAY, [], records, **ARGS)
        assert week["dinner"]["confirmed_meals"] == 1
        assert week["dinner"]["unconfirmed_meals"] == 0
        assert week["tastes"] == {"브로콜리": 1}
        assert week["calendar"][0]["meal_status"] == "confirmed"
        assert week["conflicts"] == {"school_lunch": [], "dinner": []}


def test_same_revision_with_different_content_skips_only_that_day():
    one = dinner("plan-a", ate=True, food_groups=["채소"])
    other = dinner("plan-b", ate=False)
    next_day = build_meal_record(
        household_id="h1",
        child_id="c1",
        meal_date=date(2026, 11, 3),
        plan_id="plan-c",
        ate=True,
        food_groups=["곡류"],
    )
    week = weekly_balance(DAY, [], [one, other, next_day], **ARGS)
    assert week["conflicts"]["dinner"] == ["2026-11-02"]
    assert week["calendar"][0]["meal_status"] == "conflict"
    assert week["dinner"]["confirmed_meals"] == 1  # the next day still counts
    assert week["dinner"]["food_groups"] == {"곡류": 1}

    report = monthly_report(date(2026, 11, 1), [], [one, other, next_day], **ARGS)
    assert report["summary"]["conflicts"]["dinner"] == ["2026-11-02"]
    assert report["summary"]["dinner"]["confirmed_meals"] == 1


def test_identical_replays_are_still_counted_once():
    record = dinner("plan-a", ate=True, food_groups=["채소"])
    week = weekly_balance(DAY, [], [record, dict(record)], **ARGS)
    assert week["dinner"]["confirmed_meals"] == 1
    assert week["conflicts"]["dinner"] == []


def test_revision_must_be_a_positive_integer():
    for bad in (0, -1, 1.5, True, "2"):
        with pytest.raises(ValueError, match="revision"):
            dinner("plan-a", revision=bad, ate=None)


# ---- 2. conflicting confirmed lunch -----------------------------------------------


def test_conflicting_stored_lunch_continues_as_no_lunch_info():
    first = lunch_row([{"menu": "쇠고기양팟국"}])
    second = lunch_row([{"menu": "돼지두루치기"}])
    meal = build_school_meal([first, second], source_id="s", meal_date=DAY)
    assert meal["status"] == "none"
    assert meal["reason"] == "conflicting_records"
    assert meal["items"] == []


def test_agreeing_stored_lunch_is_used_and_has_no_reason():
    row = lunch_row([{"menu": "쇠고기양팟국"}])
    meal = build_school_meal([row, dict(row)], source_id="s", meal_date=DAY)
    assert meal["status"] == "ok"
    assert meal.get("reason") is None


def test_conflicting_lunch_rows_in_the_week_are_reported_not_raised():
    beef = build_school_meal([lunch_row([{"menu": "쇠고기양팟국"}])], source_id="s", meal_date=DAY)
    pork = build_school_meal([lunch_row([{"menu": "돼지두루치기"}])], source_id="s", meal_date=DAY)
    week = weekly_balance(DAY, [beef, pork], [], **ARGS)
    assert week["conflicts"]["school_lunch"] == ["2026-11-02"]
    assert week["school_lunch"]["confirmed_meals"] == 0


# ---- Codex review before push --------------------------------------------------


def test_rows_without_revision_are_revision_one():
    record = dinner("plan-a", ate=True, food_groups=["채소"])
    legacy = {k: v for k, v in record.items() if k != "revision"}
    for records in ([record, legacy], [legacy, record]):
        week = weekly_balance(DAY, [], records, **ARGS)
        assert week["dinner"]["confirmed_meals"] == 1
        assert week["conflicts"]["dinner"] == []


def test_conflict_days_are_not_also_unrecorded():
    one = dinner("plan-a", ate=True, food_groups=["채소"])
    other = dinner("plan-b", ate=False)
    week = weekly_balance(DAY, [], [one, other], **ARGS)
    statuses = [day["meal_status"] for day in week["calendar"]]
    assert statuses.count("conflict") == 1 and statuses.count("unrecorded") == 6
    assert week["dinner"]["unrecorded_days"] == 6


@pytest.mark.parametrize("latest_ate", [None, False])
def test_newer_correction_resolves_an_older_conflict(latest_ate):
    old_a = dinner("plan-a", ate=True, food_groups=["채소"])
    old_b = dinner("plan-b", ate=False)
    newer = dinner("plan-c", revision=2, ate=latest_ate)
    for records in ([old_a, old_b, newer], [newer, old_b, old_a]):
        week = weekly_balance(DAY, [], records, **ARGS)
        assert week["conflicts"]["dinner"] == []
        assert week["dinner"]["confirmed_meals"] == 0  # unconfirmed / not eaten never count
        assert week["dinner"]["food_groups"] == {}


def test_month_totals_match_weeks_with_conflicts_and_noise():
    clash = [dinner("plan-a", ate=True, food_groups=["채소"]), dinner("plan-b", ate=False)]
    good = build_meal_record(
        household_id="h1",
        child_id="c1",
        meal_date=date(2026, 11, 10),
        plan_id="p",
        ate=True,
        food_groups=["곡류"],
    )
    noise = [
        {**good, "household_id": "other"},
        {**good, "child_id": "other"},
        {**good, "date": "2026-10-31"},
        {**good, "date": "2026-10-31", "plan_id": "x"},
    ]
    lunch = build_school_meal([lunch_row([{"menu": "쇠고기양팟국"}])], source_id="s", meal_date=DAY)
    lunches = [lunch, {**lunch, "status": "cached"}, {**lunch, "source_id": "other"}]
    report = monthly_report(date(2026, 11, 1), lunches, clash + [good] + noise, **ARGS)
    summary = report["summary"]
    assert summary["conflicts"] == {"school_lunch": [], "dinner": ["2026-11-02"]}
    assert summary["school_lunch"]["confirmed_meals"] == 1
    for key in ("confirmed_meals", "unrecorded_days"):
        assert summary["dinner"][key] == sum(w["dinner"][key] for w in report["weeks"])
    assert summary["dinner"]["unrecorded_days"] == 30 - 2


# ---- CodeRabbit review: validate every confirmed row before judging a conflict ------


@pytest.mark.parametrize(
    ("bad_items", "message"),
    [
        ([], "items list"),
        ({"menu": "돼지두루치기"}, "items list"),
        ([{"menu": " "}], "menu name"),
        ([{"allergy_numbers": [1]}], "menu name"),
    ],
)
def test_malformed_row_is_rejected_even_next_to_a_valid_one(bad_items, message):
    good = lunch_row([{"menu": "쇠고기양팟국"}])
    bad = lunch_row(bad_items)
    for rows in ([good, bad], [bad, good], [bad]):
        with pytest.raises(ValueError, match=message):
            build_school_meal(rows, source_id="s", meal_date=DAY)
