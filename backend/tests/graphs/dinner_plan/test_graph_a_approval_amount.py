"""A9 shows the same amount wording as the saved plan (approval and detail screens match)."""

import pytest
from graph_a_fakes import SALT, SOY, TOFU, Tools, choose, menu, reply, seen

from app.api.dinner_plans import Ingredient
from app.graphs.graph_a import PLAN_INGREDIENT_FIELDS, _approval_ingredient

ROWS = [
    # Scaled grams that used to show as "9.375g" on the approval screen.
    {
        "ingredient_id": "zucchini",
        "name": "호박",
        "unit": "g",
        "need_min": 9.375,
        "need_max": 9.375,
    },
    {"ingredient_id": "anchovy", "name": "국멸치", "unit": "마리", "need_min": 2, "need_max": 2},
    {"ingredient_id": "salt", "name": "소금", "unit": "적당량", "need_min": None, "need_max": None},
    {"ingredient_id": "tofu", "name": "두부", "unit": "g", "need_min": 150, "need_max": 200},
]


@pytest.mark.parametrize("row", ROWS, ids=[r["ingredient_id"] for r in ROWS])
def test_approval_wording_equals_saved_plan_wording(row):
    row = {**row, "to_buy": False}

    item = _approval_ingredient(row)

    saved = Ingredient(**{k: row[k] for k in PLAN_INGREDIENT_FIELDS})
    assert item["display_amount"] == saved.display_amount
    # The raw numbers stay for the app's own fallback.
    fields = PLAN_INGREDIENT_FIELDS
    assert {k: item[k] for k in fields} == {k: row[k] for k in fields}


def test_scaled_grams_read_as_kitchen_amount():
    row = {**ROWS[0], "to_buy": False}

    assert _approval_ingredient(row)["display_amount"] == "약 9g"


def test_approve_plan_question_carries_display_amount():
    tools = Tools(menu([TOFU], [SOY, SALT]), results=[seen("tofu")])
    runner, job = choose(tools)
    job = reply(runner, job, {"image_id": "img-1"})
    items = [
        {"ingredient_id": "soy_sauce", "present": True},
        {"ingredient_id": "salt", "present": True},
    ]
    job = reply(runner, job, {"items": items})

    assert job.pending["kind"] == "approve_plan"
    for item in job.pending["ingredients"]:
        assert "display_amount" in item
        saved = Ingredient(**{k: item[k] for k in PLAN_INGREDIENT_FIELDS})
        assert item["display_amount"] == saved.display_amount
