"""Helpers shared by planning tests (menus, meal records)."""

from conftest import all_labels, base_conditions


def confirmed_conditions(catalog, **overrides):
    labels = all_labels(catalog)
    return base_conditions(
        **{
            "product_labels": labels,
            "current_product_ids": {iid: label["product_id"] for iid, label in labels.items()},
            **overrides,
        }
    )


def confirmations(tools, conditions):
    menu = tools.rank_menus(conditions)["candidates"][0]
    return [
        {"ingredient_id": i["ingredient_id"], "present": True}
        for i in menu["photo_targets"] + menu["manual_ingredients"]
    ]
