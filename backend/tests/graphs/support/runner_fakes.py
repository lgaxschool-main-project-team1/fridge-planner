"""Runner wait points shared by runner tests (R6 #121: tests import helpers, not each other).

One pending payload (as the graph raises it) and one valid parent answer for
every confirmation kind, and the kinds a ``member`` may answer.
"""

from typing import Any

# A pending payload and a valid parent answer for every confirmation kind.
WAIT_POINTS: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "choose_sides": (
        {"options": [{"menu_id": "side-1", "place": "soup"}]},
        {"menu_ids": ["side-1"]},
    ),
    "choose_menu": (
        {"options": [{"candidate_id": "C001"}], "cannot_cook_option": True},
        {"candidate_id": "C001"},
    ),
    "choose_substitute": ({"product": {"product_id": "p1"}}, {"accepted": True}),
    "approve_substitute": ({"product": {"product_id": "p1"}}, {"approved": True}),
    "submit_fridge_image": ({"target": "fridge", "required": []}, {"image_id": "img-1"}),
    "confirm_ingredients": (
        {"final": False, "items": [{"ingredient_id": "tofu"}]},
        {"items": [{"ingredient_id": "tofu", "present": True}]},
    ),
    "choose_alternative": ({"options": [{"id": "menu:C002"}]}, {"option_id": "menu:C002"}),
    "resolve_ingredients": (
        {"items": [{"ingredient_id": "soy_sauce", "allowed": ["label_checked_ok", "exclude"]}]},
        {
            "items": [
                {
                    "ingredient_id": "soy_sauce",
                    "resolution": "label_checked_ok",
                    "basis": "product_label",
                    "product_id": "prod-1",
                    "proof_id": "proof-1",
                }
            ]
        },
    ),
    "approve_plan": ({"plan": {}}, {"approved": True}),
    "submit_schedule_image": ({"issues": []}, {"image_id": "img-1"}),
    "confirm_schedule_cells": (
        {
            "source_type": "photo",
            "source_id": "daycare",
            "cells": [],
            "image_issues": [],
            "standard_numbers_confirmed": False,
        },
        {"period": {"year": 2026, "month": 11}, "cells": [], "ranges": []},
    ),
    "confirm_meal": ({"menu": {"name": "두부 조림"}}, {"ate": True}),
    "submit_plate_image": ({"optional": True, "issues": []}, {"image_id": "plate-1"}),
    "confirm_taste": ({"vegetable": "브로콜리", "plate_state": None}, {"tasted_knowingly": True}),
}

MEMBER_KINDS = {"confirm_meal", "submit_plate_image"}  # graph B, R2 for R5 (#87)
