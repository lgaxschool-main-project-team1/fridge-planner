"""Graph C conversion (R3): NEIS dishes, schedule photo draft, confirmed rows."""

from datetime import date

import pytest

from app.planning.school_meal import (
    build_school_meal,
    draft_from_neis,
    draft_from_schedule_vision,
    meal_from_label,
    parse_allergy_marking,
    parse_neis_dishes,
    rows_from_confirmation,
)

SOURCE = "kinder:songpa-01:5y"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("⑤⑥", [5, 6]),
        ("(5.6.16)", [5, 6, 16]),
        ("5.6.16.", [5, 6, 16]),
        ("(5, 6)", [5, 6]),
        ("⑯⑤", [5, 16]),
        (None, None),
        ("", None),
        ("(25)", None),  # outside the standard 1~19 list: unconfirmed, not dropped
        ("119", None),  # one number, not 11 and 9
        ("(119)", None),
        ("⑤119", None),
        ("(5.6.119)", None),
        ("⑤(6)", None),  # mixed circled and plain numbers: unconfirmed, not merged
        ("⑤6", None),
        ("1" * 5000, None),  # huge digit run: None, not a ValueError
        ("(" + "9" * 5000 + ")", None),
        ("송파", None),  # not a marking at all
        ("5.6 땅콩", None),
    ],
)
def test_allergy_marking_parses_only_clear_standard_numbers(raw, expected):
    assert parse_allergy_marking(raw) == expected


def test_neis_dish_text_splits_menus_and_numbers():
    text = (
        "흰쌀밥 <br/>소고기미역국 (5.6.16)<br/>배추김치 (9)<BR>마파두부# (5.6.10.12.18)<br/>떡국2"
    )
    items = parse_neis_dishes(text)
    assert [(i["menu"], i["allergy_numbers"]) for i in items] == [
        ("흰쌀밥", None),  # printed without numbers: unconfirmed (#65 decision pending)
        ("소고기미역국", [5, 6, 16]),
        ("배추김치", [9]),
        ("마파두부", [5, 6, 10, 12, 18]),
        ("떡국2", None),  # a digit in the name is not a marking without parentheses
    ]
    assert items[1]["raw"] == "소고기미역국 (5.6.16)"
    assert parse_neis_dishes(None) == []


def test_meal_labels_map_without_guessing():
    assert meal_from_label("점심") == meal_from_label(" 중식 ") == "lunch"
    assert meal_from_label("저녁") == meal_from_label("석식") == "dinner"
    assert meal_from_label("간식") == "snack"
    assert meal_from_label("오전 간식") == "am_snack"
    assert meal_from_label("오후간식") == "pm_snack"
    assert meal_from_label("특식") is None
    assert meal_from_label(None) is None


VISION = {
    "period": {"year": 2026, "month": 11},
    "cells": [
        {
            "cell_id": "c1",
            "region": "18일 점심 칸",
            "day": 18,
            "meal_label": "점심",
            "menus": [
                {"name": "쌀밥", "allergy_marking_raw": None},
                {"name": "두부조림", "allergy_marking_raw": "⑤⑥"},
            ],
            "status": "read",
            "reason_codes": [],
        },
        {
            "cell_id": "c2",
            "region": "18일 오후간식 칸",
            "day": 18,
            "meal_label": "오후간식",
            "menus": None,
            "status": "needs_review",
            "reason_codes": ["small_text"],
        },
        {
            "cell_id": "c3",
            "region": "19일 ?",
            "day": 19,
            "meal_label": "특식",
            "menus": [{"name": "떡", "allergy_marking_raw": None}],
            "status": "read",
            "reason_codes": [],
        },
    ],
    "image_issues": [{"reason_code": "cropped", "region": "표 하단"}],
}


def test_draft_keeps_numbers_unconfirmed_until_the_standard_list_is_confirmed():
    draft = draft_from_schedule_vision(VISION)
    tofu = draft["cells"][0]["menus"][1]
    assert tofu["allergy_numbers"] is None and tofu["allergy_marking_raw"] == "⑤⑥"
    confirmed = draft_from_schedule_vision(VISION, standard_numbers_confirmed=True)
    assert confirmed["cells"][0]["menus"][1]["allergy_numbers"] == [5, 6]
    assert confirmed["cells"][0]["menus"][0]["allergy_numbers"] is None


def test_draft_marks_what_the_parent_must_answer():
    draft = draft_from_schedule_vision(VISION)
    first, snack, unknown = draft["cells"]
    assert (first["date"], first["meal"], first["needs_review"]) == ("2026-11-18", "lunch", False)
    assert snack["meal"] == "pm_snack" and snack["menus"] is None and snack["needs_review"]
    assert unknown["meal"] is None and unknown["needs_review"]
    assert draft["image_issues"] == [{"reason_code": "cropped", "region": "표 하단"}]
    no_period = draft_from_schedule_vision({**VISION, "period": {"year": None, "month": None}})
    assert all(c["date"] is None and c["needs_review"] for c in no_period["cells"])
    bad_day = draft_from_schedule_vision(
        {"period": {"year": 2026, "month": 2}, "cells": [{**VISION["cells"][0], "day": 30}]}
    )
    assert bad_day["cells"][0]["date"] is None
    assert draft_from_schedule_vision(
        {"period": {}, "cells": [], "image_issues": [{"reason_code": "not_target"}]}
    )["not_target"]


def test_confirmed_rows_feed_build_school_meal():
    confirmation = {
        "period": {"year": 2026, "month": 11},
        "cells": [
            {
                "date": "2026-11-18",
                "meal": "lunch",
                "menus": [
                    {"name": "쌀밥", "allergy_numbers": None},
                    {"name": "두부조림 ", "allergy_numbers": [6, 5]},
                ],
            },
            {
                "date": "2026-11-18",
                "meal": "pm_snack",
                "menus": [{"name": "우유", "allergy_numbers": [2]}],
            },
            {"date": "2026-11-19", "meal": "lunch", "menus": [], "confirmed_empty": True},
        ],
    }
    rows = rows_from_confirmation(confirmation, source_id=SOURCE)
    assert rows[0]["items"][1] == {"menu": "두부조림", "allergy_numbers": [5, 6]}
    assert rows[2] == {
        "source_id": SOURCE,
        "date": "2026-11-19",
        "meal": "lunch",
        "confirmed": True,
        "items": [],
        "confirmed_empty": True,
    }
    for meal in ("dinner", "snack"):
        confirmed = {
            "cells": [{"date": "2026-11-18", "meal": meal, "menus": [{"name": "우유"}]}],
        }
        rows.extend(rows_from_confirmation(confirmed, source_id=SOURCE))
    assert [row["meal"] for row in rows if row["date"] == "2026-11-18"] == [
        "lunch",
        "pm_snack",
        "dinner",
        "snack",
    ]
    lunch = build_school_meal(
        rows, source_id=SOURCE, meal_date=date(2026, 11, 18), allergies=["대두"]
    )
    assert [i["menu"] for i in lunch["items"]] == ["쌀밥", "두부조림"]
    assert lunch["items"][1]["allergen_matches"] == ["soybean"]
    assert lunch["items"][0]["allergen_matches"] is None  # unconfirmed, not "none"


def test_confirmed_no_meal_is_not_an_error_and_differs_from_no_data():
    empty = {
        "source_id": SOURCE,
        "date": "2026-11-19",
        "meal": "lunch",
        "confirmed": True,
        "items": [],
        "confirmed_empty": True,
    }
    meal = build_school_meal([empty], source_id=SOURCE, meal_date=date(2026, 11, 19))
    assert meal["status"] == "none" and meal["reason"] == "confirmed_no_meal"
    missing = build_school_meal([], source_id=SOURCE, meal_date=date(2026, 11, 19))
    assert missing["status"] == "none" and "reason" not in missing
    # An empty list without the parent's explicit confirmation is still malformed.
    with pytest.raises(ValueError, match="items list"):
        build_school_meal(
            [{k: v for k, v in empty.items() if k != "confirmed_empty"}],
            source_id=SOURCE,
            meal_date=date(2026, 11, 19),
        )
    # Confirmed empty vs. a row with menus for the same day: neither is trusted.
    full = {**empty, "items": [{"menu": "쌀밥"}]}
    full.pop("confirmed_empty")
    both = build_school_meal([empty, full], source_id=SOURCE, meal_date=date(2026, 11, 19))
    assert both["reason"] == "conflicting_records"


@pytest.mark.parametrize(
    ("cell", "message"),
    [
        ({"date": None, "meal": "lunch", "menus": [{"name": "쌀밥"}]}, "date"),
        ({"date": "2026-02-30", "meal": "lunch", "menus": [{"name": "쌀밥"}]}, "date"),
        ({"date": "2026-11-18", "meal": "unknown", "menus": [{"name": "쌀밥"}]}, "meal"),
        ({"date": "2026-11-18", "meal": "lunch", "menus": []}, "confirmed_empty"),
        ({"date": "2026-11-18", "meal": "lunch", "menus": None}, "confirmed_empty"),
        ({"date": "2026-11-18", "meal": "lunch", "menus": [{"name": " "}]}, "name"),
        (
            {
                "date": "2026-11-18",
                "meal": "lunch",
                "menus": [{"name": "쌀밥", "allergy_numbers": [25]}],
            },
            "standard",
        ),
        (
            {
                "date": "2026-11-18",
                "meal": "lunch",
                "menus": [{"name": "쌀밥"}],
                "confirmed_empty": True,
            },
            "must not",
        ),
    ],
)
def test_ambiguous_confirmations_are_rejected_not_guessed(cell, message):
    with pytest.raises(ValueError, match=message):
        rows_from_confirmation({"cells": [cell]}, source_id=SOURCE)


def test_one_cell_per_date_and_meal_and_source_required():
    cell = {"date": "2026-11-18", "meal": "lunch", "menus": [{"name": "쌀밥"}]}
    with pytest.raises(ValueError, match="one confirmed cell"):
        rows_from_confirmation({"cells": [cell, cell]}, source_id=SOURCE)
    with pytest.raises(ValueError, match="source_id"):
        rows_from_confirmation({"cells": [cell]}, source_id="")


def test_neis_two_number_groups_stay_unconfirmed_and_symbols_are_trimmed():
    """R6 #66: reading only the last group would drop 7 (mackerel) as confirmed."""
    assert parse_neis_dishes("고등어구이 (7)(13)") == [
        {"menu": "고등어구이", "allergy_numbers": None, "raw": "고등어구이 (7)(13)"}
    ]
    # An invalid earlier group must not stop the check (CodeRabbit #66).
    for text in ("고등어구이 (7)(25)(13)", "고등어구이 (25)(13)", "고등어구이 (7) (13)"):
        assert parse_neis_dishes(text)[0]["allergy_numbers"] is None
        assert parse_neis_dishes(text)[0]["menu"] == "고등어구이"
    assert parse_neis_dishes("닭갈비(국내산) (5.13.15)")[0] == {
        "menu": "닭갈비(국내산)",
        "allergy_numbers": [5, 13, 15],
        "raw": "닭갈비(국내산) (5.13.15)",
    }
    assert parse_neis_dishes("*현미밥")[0]["menu"] == "현미밥"
    assert parse_neis_dishes("요구르트(딸기)")[0]["allergy_numbers"] is None


def test_neis_rows_become_a_c6_draft_for_parent_confirmation():
    rows = [
        {
            "source_id": "neis:B10:7010057",
            "date": "2026-11-18",
            "meal": "lunch",
            "items": parse_neis_dishes("흰쌀밥 <br/>소고기미역국 (5.6.16)"),
        },
        {"source_id": "neis:B10:7010057", "date": "2026-11-31", "meal": "lunch", "items": []},
    ]
    draft = draft_from_neis(rows)
    ok, bad = draft["cells"]
    assert draft["period"] == {"year": 2026, "month": 11}
    assert draft["standard_numbers_confirmed"] and draft["image_issues"] == []
    assert ok["date"] == "2026-11-18" and ok["meal"] == "lunch" and not ok["needs_review"]
    assert ok["menus"][1] == {
        "name": "소고기미역국",
        "allergy_numbers": [5, 6, 16],
        "allergy_marking_raw": "소고기미역국 (5.6.16)",
    }
    assert ok["menus"][0]["allergy_numbers"] is None
    assert bad["date"] is None and bad["needs_review"]
    # The parent's confirmed answer saves through the same path as photos.
    saved = rows_from_confirmation(
        {"cells": [{"date": ok["date"], "meal": ok["meal"], "menus": ok["menus"]}]},
        source_id="neis:B10:7010057",
    )
    assert saved[0]["items"][1] == {"menu": "소고기미역국", "allergy_numbers": [5, 6, 16]}
    assert draft_from_neis(None)["cells"] == []
