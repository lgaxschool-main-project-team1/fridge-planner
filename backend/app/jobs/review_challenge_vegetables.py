"""List aggregate pending vegetable names or record an operator's catalog review."""

import argparse
import json
from contextlib import closing

from app.db.connection import open_mysql
from app.planning.catalog import load_catalog


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_subparsers(dest="action", required=True)
    listing = choices.add_parser("list")
    listing.add_argument("--limit", type=int, default=50, choices=range(1, 101), metavar="1..100")
    linking = choices.add_parser("link")
    linking.add_argument("vegetable")
    linking.add_argument("ingredient_id")
    rejecting = choices.add_parser("reject")
    rejecting.add_argument("vegetable")
    rejecting.add_argument("reason", choices=("not_vegetable", "unverified", "duplicate"))
    args = parser.parse_args()

    if args.action == "link":
        ingredient = load_catalog().ingredients.get(args.ingredient_id)
        if (
            not ingredient
            or ingredient.get("challenge") is not True
            or ingredient.get("allergens_reviewed") is False
        ):
            parser.error("The ingredient must be a reviewed challenge vegetable in the catalog.")
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        if args.action == "list":
            cursor.execute(
                "SELECT vegetable, COUNT(*) FROM challenge_vegetable_request "
                "WHERE review_status='pending_review' GROUP BY vegetable "
                "ORDER BY COUNT(*) DESC, vegetable LIMIT %s",
                (args.limit,),
            )
            rows = [
                {"vegetable": name, "pending_households": count}
                for name, count in cursor.fetchall()
            ]
            print(json.dumps(rows, ensure_ascii=False))
            return
        linked = args.action == "link"
        cursor.execute(
            "UPDATE challenge_vegetable_request SET review_status=%s, ingredient_id=%s, "
            "rejection_reason=%s, reviewer_role='R3', reviewed_at=UTC_TIMESTAMP(6) "
            "WHERE review_status='pending_review' AND vegetable=%s",
            (
                "linked" if linked else "rejected",
                args.ingredient_id if linked else None,
                None if linked else args.reason,
                args.vegetable,
            ),
        )
        print(f"Updated review records: {cursor.rowcount}")


if __name__ == "__main__":
    main()
