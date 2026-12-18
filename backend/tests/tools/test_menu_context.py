from contextlib import nullcontext
from datetime import date
from unittest.mock import Mock, call

import pytest

from app.db.households.consents import ServiceConsentRequired
from app.db.households.meal_source import MealSource
from app.tools import menu_context

HOUSEHOLD = "home-1"
CHILD = "child-1"
SOURCE = "neis:B10:1234567"
TODAY = "2026-12-01"


@pytest.fixture(autouse=True)
def service_consent(monkeypatch):
    guard = Mock()
    monkeypatch.setattr(menu_context, "require_service_consent", guard)
    monkeypatch.setattr(menu_context, "read_confirmed_menus", Mock(return_value={"C001": 3}))
    return guard


def test_context_does_not_read_profile_or_child_ids_after_revocation(monkeypatch, service_consent):
    connection = Mock()
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(connection))
    service_consent.side_effect = ServiceConsentRequired
    profile = Mock()
    children = Mock()
    monkeypatch.setattr(menu_context, "read_profile_menu_snapshot", profile)
    monkeypatch.setattr(menu_context, "read_recommendation_child_ids", children)

    with pytest.raises(ServiceConsentRequired):
        menu_context.build_menu_context(HOUSEHOLD, TODAY, conditions={})

    service_consent.assert_called_once_with(connection.cursor.return_value, HOUSEHOLD, lock=True)
    profile.assert_not_called()
    children.assert_not_called()


def test_menu_context_refreshes_allergies_and_excludes_today_from_history(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(connection))

    profile = Mock(
        return_value=(
            7,
            {
                "allergy_status": "unknown",
                "allergies": [],
                "servings": {"adults": 1, "children": 2},
            },
        )
    )
    monkeypatch.setattr(menu_context, "read_profile_menu_snapshot", profile)

    today_lunch = {
        "source_id": SOURCE,
        "date": TODAY,
        "meal": "lunch",
        "confirmed": True,
        "items": [{"menu": "현미밥", "allergy_numbers": None}],
    }
    previous_lunch = {**today_lunch, "date": "2026-11-24"}
    reader = Mock(return_value=[previous_lunch, today_lunch])
    monkeypatch.setattr(menu_context, "read_confirmed_school_meals", reader)

    def build_lunch(rows, *, source_id, meal_date, allergies):
        (row,) = rows
        assert row["date"] == meal_date.isoformat()
        assert allergies == []
        return {
            "source_id": source_id,
            "date": row["date"],
            "meal": "lunch",
            "status": "ok",
            "items": [{"food_groups": ["곡류"], "food_group_source": "reviewed"}],
        }

    monkeypatch.setattr(menu_context, "build_school_meal", build_lunch)

    dinner = {
        "household_id": HOUSEHOLD,
        "child_id": CHILD,
        "meal": "dinner",
        "date": "2026-11-30",
        "status": "confirmed",
        "food_groups": ["채소"],
        "vegetable": None,
        "tasted_knowingly": None,
    }

    result = menu_context.build_menu_context(
        HOUSEHOLD,
        TODAY,
        child_id=CHILD,
        school_source_id=SOURCE,
        dinners=[
            dinner,
            {**dinner, "date": TODAY, "food_groups": ["과일"]},
            {**dinner, "date": "2026-11-23", "food_groups": ["유제품"]},
            {**dinner, "child_id": "other-child", "food_groups": ["단백질"]},
        ],
        favorite_menu_ids=["favorite-1"],
        recent_menu_ids=["recent-1"],
        yesterday_menu_ids=[],
        conditions={"allergy_status": "known", "allergies": ["대두"]},
    )

    profile.assert_called_once_with(connection, household_id=HOUSEHOLD)
    reader.assert_called_once_with(
        connection,
        household_id=HOUSEHOLD,
        source_id=SOURCE,
        start=date(2026, 11, 24),
        end=date(2026, 12, 1),
    )
    assert result["conditions"] == {
        **profile.return_value[1],
        "confirmed_menus": {"C001": 3},
        "profile_version": 7,
    }
    assert result["school_schedules"] == [today_lunch]
    assert result["food_group_counts"] == {"곡류": 1, "채소": 1}
    assert result["favorite_menu_ids"] == ["favorite-1"]
    assert result["recent_menu_ids"] == ["recent-1"]


def test_profile_ingredient_excludes_reviewed_menu(monkeypatch, verified_catalog):
    import json

    from app.planning.menu_tools import R3MenuTools

    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = (
        1,
        json.dumps({"members": [{"member_id": CHILD, "kind": "child"}]}),
        json.dumps([{"member_id": CHILD, "status": "present", "ingredients": ["양파"]}]),
    )
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(menu_context, "read_recommendation_child_ids", lambda *_a, **_k: [CHILD])
    monkeypatch.setattr(menu_context, "read_child_meal_source_ids", lambda *_a, **_k: {})
    context = menu_context.build_menu_context(
        HOUSEHOLD,
        TODAY,
        child_id=CHILD,
        school_source_id=None,
        dinners=[],
        favorite_menu_ids=[],
        recent_menu_ids=[],
        yesterday_menu_ids=[],
        conditions={},
    )

    conditions = context["conditions"]
    rank = R3MenuTools(verified_catalog).rank_menus
    assert rank({**conditions, "required_exclusions": []})["candidates"]
    assert conditions["allergies"] == []
    assert conditions["required_exclusions"] == ["양파"]
    assert rank(conditions)["candidates"] == []


def test_menu_context_uses_the_saved_photo_source(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(
        menu_context, "read_profile_menu_snapshot", lambda *_args, **_kwargs: (7, {"allergies": []})
    )
    source = MealSource("daycare", "우리집 어린이집", "photo:우리집 어린이집")
    monkeypatch.setattr(menu_context, "read_recommendation_child_ids", Mock(return_value=[CHILD]))
    read_source = Mock(return_value={CHILD: source.source_id})
    monkeypatch.setattr(menu_context, "read_child_meal_source_ids", read_source)
    lunch = {"source_id": source.source_id, "date": TODAY, "meal": "lunch", "confirmed": True}
    read_lunch = Mock(return_value=[lunch])
    monkeypatch.setattr(menu_context, "read_confirmed_school_meals", read_lunch)

    context = menu_context.build_menu_context(
        HOUSEHOLD,
        TODAY,
        child_id=CHILD,
        dinners=[],
        favorite_menu_ids=[],
        recent_menu_ids=[],
        yesterday_menu_ids=[],
        conditions={},
    )

    read_source.assert_called_once_with(connection, household_id=HOUSEHOLD, child_ids=[CHILD])
    read_lunch.assert_called_once()
    assert read_lunch.call_args.kwargs["source_id"] == source.source_id
    assert read_lunch.call_args.kwargs["household_id"] == HOUSEHOLD
    assert context["school_source_id"] == source.source_id
    assert context["school_schedules"] == [lunch]
    assert context["school_sources"] == [
        {"child_id": CHILD, "source_id": source.source_id, "schedules": [lunch]}
    ]


def test_menu_context_loads_every_childs_lunch_for_today(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(
        menu_context, "read_profile_menu_snapshot", lambda *_args, **_kwargs: (7, {"allergies": []})
    )
    school, daycare = "neis:B10:1234567", "photo:우리 어린이집"
    sibling, cousin = "child-2", "child-3"
    monkeypatch.setattr(
        menu_context,
        "read_recommendation_child_ids",
        Mock(return_value=[CHILD, sibling, cousin, "child-4"]),
    )
    # child-4 has no source; child-3 shares the first child's school.
    monkeypatch.setattr(
        menu_context,
        "read_child_meal_source_ids",
        Mock(return_value={CHILD: school, sibling: daycare, cousin: school}),
    )

    def lunch(source_id, day):
        return {
            "source_id": source_id,
            "date": day,
            "meal": "lunch",
            "confirmed": True,
            "items": [{"menu": "현미밥", "allergy_numbers": None}],
        }

    def read(_connection, *, household_id, source_id, start, end):
        rows = {school: [lunch(school, "2026-11-30"), lunch(school, TODAY)]}
        return rows.get(source_id, [lunch(source_id, TODAY)])

    read_lunch = Mock(side_effect=read)
    monkeypatch.setattr(menu_context, "read_confirmed_school_meals", read_lunch)

    context = menu_context.build_menu_context(
        HOUSEHOLD,
        TODAY,
        dinners=[],
        favorite_menu_ids=[],
        recent_menu_ids=[],
        yesterday_menu_ids=[],
        conditions={},
    )

    # The weekly counts follow the first child; other schools are read for today only.
    assert [call.kwargs for call in read_lunch.call_args_list] == [
        {
            "household_id": HOUSEHOLD,
            "source_id": school,
            "start": date(2026, 11, 24),
            "end": date(2026, 12, 1),
        },
        {
            "household_id": HOUSEHOLD,
            "source_id": daycare,
            "start": date(2026, 12, 1),
            "end": date(2026, 12, 1),
        },
    ]
    assert context["school_source_id"] == school
    assert context["school_schedules"] == [lunch(school, TODAY)]
    assert context["school_sources"] == [
        {"child_id": CHILD, "source_id": school, "schedules": [lunch(school, TODAY)]},
        {"child_id": sibling, "source_id": daycare, "schedules": [lunch(daycare, TODAY)]},
        {"child_id": cousin, "source_id": school, "schedules": [lunch(school, TODAY)]},
        # No source yet: kept so graph A does not read the household lunch as complete.
        {"child_id": "child-4", "source_id": None, "schedules": []},
    ]


def test_menu_context_loads_saved_favorites_when_adapter_has_no_override(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(
        menu_context,
        "read_profile_menu_snapshot",
        Mock(return_value=(7, {"allergy_status": "unknown", "allergies": []})),
    )
    monkeypatch.setattr(menu_context, "read_recommendation_child_ids", Mock(return_value=[CHILD]))
    monkeypatch.setattr(menu_context, "read_child_meal_source_ids", Mock(return_value={}))
    read = Mock(return_value=(2, ["F3065", "F0673"]))
    monkeypatch.setattr(menu_context, "read_favorite_menus", read)

    result = menu_context.build_menu_context(
        HOUSEHOLD,
        TODAY,
        child_id=CHILD,
        dinners=[],
        recent_menu_ids=[],
        yesterday_menu_ids=[],
        conditions={},
    )
    assert result["favorite_menu_ids"] == ["F3065", "F0673"]
    read.assert_called_once_with(connection, HOUSEHOLD)


def test_menu_context_reads_registered_child_history(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(menu_context, "read_profile_menu_snapshot", Mock(return_value=(7, {})))
    monkeypatch.setattr(menu_context, "read_favorite_menus", Mock(return_value=(0, [])))
    monkeypatch.setattr(menu_context, "read_child_meal_source_ids", Mock(return_value={}))
    children = Mock(return_value=[CHILD, "child-2"])
    monkeypatch.setattr(menu_context, "read_recommendation_child_ids", children)
    dinner = {
        "household_id": HOUSEHOLD,
        "child_id": CHILD,
        "meal": "dinner",
        "date": "2026-11-30",
        "status": "confirmed",
        "food_groups": ["채소"],
        "vegetable": None,
        "tasted_knowingly": None,
    }
    read_dinners = Mock(return_value=[dinner])
    read_menus = Mock(side_effect=[["C002", "C001", "C002"], ["C002", "C002"]])
    monkeypatch.setattr(menu_context, "read_meal_records", read_dinners)
    monkeypatch.setattr(menu_context, "read_recent_confirmed_menu_ids", read_menus)

    context = menu_context.build_menu_context(HOUSEHOLD, TODAY, conditions={})

    children.assert_called_once_with(connection, household_id=HOUSEHOLD)
    read_dinners.assert_called_once_with(
        connection, HOUSEHOLD, CHILD, date(2026, 11, 24), date(2026, 11, 30)
    )
    assert read_menus.call_args_list == [
        call(connection, HOUSEHOLD, [CHILD, "child-2"], date(2026, 11, 24), date(2026, 12, 1)),
        call(connection, HOUSEHOLD, [CHILD, "child-2"], date(2026, 11, 30), date(2026, 12, 1)),
    ]
    assert context["recent_menu_ids"] == ["C002", "C001", "C002"]
    assert context["yesterday_menu_ids"] == ["C002"]
    assert context["food_group_counts"] == {"채소": 1}


def test_menu_context_does_not_read_dinners_without_a_registered_child(monkeypatch):
    monkeypatch.setattr(menu_context, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(menu_context, "read_profile_menu_snapshot", Mock(return_value=(7, {})))
    monkeypatch.setattr(menu_context, "read_favorite_menus", Mock(return_value=(0, [])))
    monkeypatch.setattr(menu_context, "read_child_meal_source_ids", Mock(return_value={}))
    monkeypatch.setattr(menu_context, "read_recommendation_child_ids", Mock(return_value=[]))
    read = Mock()
    monkeypatch.setattr(menu_context, "read_meal_records", read)
    monkeypatch.setattr(menu_context, "read_recent_confirmed_menu_ids", read)

    context = menu_context.build_menu_context(HOUSEHOLD, TODAY, conditions={})

    read.assert_not_called()
    assert context["recent_menu_ids"] == []
    assert context["yesterday_menu_ids"] == []
    assert context["food_group_counts"] == {}
