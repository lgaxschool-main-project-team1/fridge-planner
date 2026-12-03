from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.tools.meal_plan_vision import MealPlanVisionResult

EXPLICIT_EMPTY = {
    "cell_id": "c1",
    "region": "18일 점심",
    "day": 18,
    "meal_label": "점심",
    "menus": [],
    "status": "read",
    "reason_codes": [],
}


def meal_plan(*cells):
    return {
        "period": {"year": 2026, "month": 8},
        "cells": deepcopy(list(cells)),
        "image_issues": [],
    }


def test_explicit_empty_and_unreadable_cells_stay_distinct():
    unreadable = {
        **EXPLICIT_EMPTY,
        "cell_id": "c2",
        "region": "18일 저녁",
        "meal_label": "저녁",
        "menus": None,
        "status": "needs_review",
        "reason_codes": ["small_text"],
    }
    values = MealPlanVisionResult.model_validate(meal_plan(EXPLICIT_EMPTY, unreadable))
    assert values.cells[0].menus == []
    assert values.cells[1].menus is None


@pytest.mark.parametrize(
    "changes",
    [
        {"menus": None},
        {"day": 32},
        {"day": True},
        {"day": None},
        {"meal_label": " "},
        {"meal_label": "\t"},
        {"reason_codes": ["blur"]},
        {"status": "needs_review"},
    ],
)
def test_invalid_cell_state_is_rejected(changes):
    with pytest.raises(ValidationError):
        MealPlanVisionResult.model_validate(meal_plan({**EXPLICIT_EMPTY, **changes}))


def test_unreadable_meal_label_can_be_reported_for_review():
    unreadable = {
        **EXPLICIT_EMPTY,
        "meal_label": None,
        "status": "needs_review",
        "reason_codes": ["meal_unclear"],
    }
    cell = MealPlanVisionResult.model_validate(meal_plan(unreadable)).cells[0]
    assert cell.meal_label is None
    assert cell.reason_codes == ["meal_unclear"]


def test_duplicate_cell_ids_and_impossible_days_are_rejected():
    with pytest.raises(ValidationError, match="identifiers must be unique"):
        MealPlanVisionResult.model_validate(meal_plan(EXPLICIT_EMPTY, EXPLICIT_EMPTY))

    result = meal_plan({**EXPLICIT_EMPTY, "day": 29})
    result["period"]["month"] = 2
    with pytest.raises(ValidationError, match="outside the stated month"):
        MealPlanVisionResult.model_validate(result)


def test_unknown_period_and_not_target_require_explicit_issues():
    result = meal_plan(EXPLICIT_EMPTY)
    result["period"] = {"year": None, "month": None}
    with pytest.raises(ValidationError, match="unknown period"):
        MealPlanVisionResult.model_validate(result)
    result["image_issues"] = [{"reason_code": "period_unknown", "region": None}]
    assert MealPlanVisionResult.model_validate(result).period.month is None

    result["image_issues"] = [{"reason_code": "not_target", "region": None}]
    with pytest.raises(ValidationError, match="non-target"):
        MealPlanVisionResult.model_validate(result)
    result["cells"] = []
    assert MealPlanVisionResult.model_validate(result).cells == []


@pytest.mark.parametrize("region", [None, "", "  "])
def test_cropped_image_issue_requires_nonblank_region(region):
    result = meal_plan()
    result["image_issues"] = [{"reason_code": "cropped", "region": region}]
    with pytest.raises(ValidationError, match="Cropped image issues require a region"):
        MealPlanVisionResult.model_validate(result)


def test_cropped_image_issue_preserves_region():
    result = meal_plan()
    result["image_issues"] = [{"reason_code": "cropped", "region": "bottom of the table"}]
    parsed = MealPlanVisionResult.model_validate(result)
    assert parsed.image_issues[0].region == "bottom of the table"


def test_duplicate_date_and_meal_require_distinct_slots():
    second_cell = {**EXPLICIT_EMPTY, "cell_id": "c2", "meal_label": " 점심 "}
    with pytest.raises(ValidationError, match="date and meal combinations"):
        MealPlanVisionResult.model_validate(meal_plan(EXPLICIT_EMPTY, second_cell))

    second_cell["meal_label"] = "저녁"
    assert (
        len(MealPlanVisionResult.model_validate(meal_plan(EXPLICIT_EMPTY, second_cell)).cells) == 2
    )


def test_known_period_cannot_be_marked_unknown():
    result = meal_plan(EXPLICIT_EMPTY)
    result["image_issues"] = [{"reason_code": "period_unknown", "region": None}]
    with pytest.raises(ValidationError, match="known period"):
        MealPlanVisionResult.model_validate(result)


@pytest.mark.parametrize("name", ["", " \t "])
def test_blank_menu_names_are_rejected(name):
    cell = {**EXPLICIT_EMPTY, "menus": [{"name": name, "allergy_marking_raw": None}]}
    with pytest.raises(ValidationError, match="menu names must not be blank"):
        MealPlanVisionResult.model_validate(meal_plan(cell))
