"""Delete beta participant households after the test (#386, #118).

Dry-run by default: prints row counts per table and the photo object count, and
changes nothing. ``--apply`` runs two transactions:

0. A short one that refuses a household with work in flight (queued, running or
   resuming jobs, photos mid-upload or mid-crop) and expires its waiting jobs, so
   a late answer gets 409 instead of resuming a job whose checkpoint will go.
1. One that stays open until the end. It locks the household row and, with
   locking reads, the household's job and photo rows (InnoDB also locks the gap
   after them). Job creation and resumes take a shared lock on the household,
   uploads insert a photo row, and the plate crop updates the photo row, so all
   of them wait. Under those locks it plans the purge once, then deletes

   a. photo objects (originals and calendar copies) from the private bucket,
   b. LangGraph checkpoints of the household's jobs,
   c. every household row, children first,
   d. login rows of members who belong to no other household (unless
      ``--keep-users``),

   and commits. A failure rolls the rows back, so the next run finds them again.
   Requests for the household wait meanwhile and may hit the lock wait timeout.

Run it from the API container: it needs the API role for S3 DELETE. Backups
made before the run still hold the data until they rotate out.
Output carries counts only, never names, keys or photo paths.
"""

import argparse
import json
import os
import sys
from collections.abc import Callable, Iterable
from contextlib import closing
from uuid import UUID

from app.db.checkpointer import open_mysql_checkpointer
from app.db.connection import open_mysql

# Jobs still being worked on would write after the delete.
ACTIVE_STATUSES = ("queued", "running", "resuming")

_JOBS = "SELECT id, status FROM agent_job WHERE household_id=%s"
_PLANS = "SELECT id FROM dinner_plan WHERE household_id=%s"
_ITEMS = "SELECT id FROM shopping_item WHERE household_id=%s"
_IMAGE_KEYS = (
    "SELECT id, image_type, status, original_object_key, finalized_object_key "
    "FROM household_image WHERE household_id=%s"
)
# Photos whose object may still be written after the delete.
BUSY_IMAGE_STATUSES = ("uploading", "finalizing")
_EXPIRE_WAITING = (
    "UPDATE agent_job SET status='expired', version=version+1, accepted_input=NULL, "
    "next_dispatch_at=NULL, completed_at=UTC_TIMESTAMP(6), updated_at=UTC_TIMESTAMP(6) "
    "WHERE household_id=%s AND status='waiting'"
)
_MEMBERS = "SELECT user_id FROM household_membership WHERE household_id=%s"
_EXISTS = "SELECT id FROM household WHERE id=%s FOR UPDATE"
# Household creation and invitation acceptance keep their replay under household_id ''
# with the household in the result. A member kept for another household would
# otherwise replay a deleted household ID as a success.
_REPLAYS = "FROM idempotency_record WHERE household_id = '' AND result->>'$.household_id' = %s"
_REPLAY_ROWS = "idempotency_record_replay"

# (table, column, scope) in delete order. Scope picks the id list the column holds.
HOUSEHOLD_TABLES: tuple[tuple[str, str, str], ...] = (
    ("shopping_partner_request", "item_id", "items"),
    ("shopping_item", "household_id", "household"),
    ("household_recipe_stock_use", "plan_id", "plans"),
    ("dinner_plan_child_job", "plan_id", "plans"),
    ("monthly_report_job", "household_id", "household"),
    ("school_meal_save", "job_id", "jobs"),
    ("meal_record_write", "job_id", "jobs"),
    ("meal_photo_cleanup", "household_id", "household"),
    ("meal_record", "household_id", "household"),
    ("dinner_plan", "household_id", "household"),
    ("school_meal", "household_id", "household"),
    ("idempotency_record", "household_id", "household"),
    ("dinner_label_declaration", "household_id", "household"),
    ("agent_job", "household_id", "household"),
    ("household_stock_package", "household_id", "household"),
    ("household_ingredient_stock", "household_id", "household"),
    ("household_image", "household_id", "household"),
    ("household_menu_confirmation", "household_id", "household"),
    ("household_favorite_menus", "household_id", "household"),
    ("household_challenge", "household_id", "household"),
    ("challenge_vegetable_request", "household_id", "household"),
    ("child_meal_source", "household_id", "household"),
    ("household_meal_source", "household_id", "household"),
    ("household_profile", "household_id", "household"),
    ("household_invitation", "household_id", "household"),
    ("household_consent_history", "household_id", "household"),
    ("household_membership", "household_id", "household"),
    ("household", "id", "household"),
)

# Login rows of a member left with no household, children first.
USER_TABLES: tuple[tuple[str, str], ...] = (
    # Household creation and invitation acceptance keep their replay under
    # household_id '' with the household ID in the result, so delete by user too.
    ("idempotency_record", "user_id IN ({ids})"),
    (
        "auth_refresh_token",
        "session_id IN (SELECT id FROM auth_refresh_session WHERE user_id IN ({ids}))",
    ),
    ("auth_refresh_session", "user_id IN ({ids})"),
    ("auth_identity", "user_id IN ({ids})"),
    ("email_credential", "user_id IN ({ids})"),
    ("username_credential", "user_id IN ({ids})"),
    ("app_user", "id IN ({ids})"),
)


class PurgeRefused(RuntimeError):
    """The household cannot be purged safely right now."""


def _column(cursor, sql: str, args: tuple) -> list[str]:
    cursor.execute(sql, args)
    return [row[0] for row in cursor.fetchall()]


def _marks(values: Iterable) -> str:
    return ", ".join(["%s"] * len(list(values)))


def _scope(household_id: str, jobs: list[str], plans: list[str], items: list[str]):
    return {"household": [household_id], "jobs": jobs, "plans": plans, "items": items}


def _calendar_key(household_id: str, image_id: str) -> str:
    # Same key the plate crop writes (app/tools/images/plate.py). It can exist while
    # finalized_object_key is still NULL when the crop's DB commit failed.
    return f"images/{household_id}/plate_after/{image_id}/calendar"


def plan_household(cursor, household_id: str, *, lock: bool = False) -> dict:
    """Collect what a purge of one household touches, without changing anything.

    With ``lock`` the job and photo rows are read with ``FOR UPDATE``: nobody can
    resume, crop or add to them until the caller's transaction ends.
    """
    suffix = " FOR UPDATE" if lock else ""
    cursor.execute(_JOBS + suffix, (household_id,))
    job_rows = cursor.fetchall()
    jobs = [job_id for job_id, _ in job_rows]
    statuses = [status for _, status in job_rows]
    plans = _column(cursor, _PLANS, (household_id,))
    items = _column(cursor, _ITEMS, (household_id,))
    cursor.execute(_IMAGE_KEYS + suffix, (household_id,))
    keys: set[str] = set()
    busy_images = 0
    for image_id, image_type, status, original, finalized in cursor.fetchall():
        busy_images += status in BUSY_IMAGE_STATUSES
        keys.update(key for key in (original, finalized) if key)
        if image_type == "plate_after":
            keys.add(_calendar_key(household_id, image_id))
    members = _column(cursor, _MEMBERS, (household_id,))
    scope = _scope(household_id, jobs, plans, items)
    rows = {}
    for table, column, kind in HOUSEHOLD_TABLES:
        ids = scope[kind]
        if not ids:
            rows[table] = 0
            continue
        cursor.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {column} IN ({_marks(ids)})",  # noqa: S608
            tuple(ids),
        )
        rows[table] = cursor.fetchone()[0]
    cursor.execute(f"SELECT COUNT(*) {_REPLAYS}", (household_id,))  # noqa: S608
    rows[_REPLAY_ROWS] = cursor.fetchone()[0]
    return {
        "jobs": jobs,
        "plans": plans,
        "items": items,
        "object_keys": sorted(keys),
        "members": members,
        "active_jobs": sum(status in ACTIVE_STATUSES for status in statuses),
        "waiting_jobs": statuses.count("waiting"),
        "busy_images": busy_images,
        "rows": rows,
    }


# Rows outside the purged households that point at a user (FK to app_user).
# Such a user is kept so the delete never breaks another household's history.
_USER_REFERENCES: tuple[tuple[str, str], ...] = (
    ("household_membership", "user_id"),
    ("household_consent_history", "changed_by"),
    ("household_invitation", "created_by"),
    ("household_invitation", "accepted_by"),
    ("household_image", "uploaded_by"),
    ("household_menu_confirmation", "confirmed_by"),
)


def users_left_alone(
    cursor, members: list[str], household_ids: list[str], *, lock: bool = False
) -> list[str]:
    """Members nothing outside the purged households refers to.

    With ``lock`` the user rows are locked first and the references are read with
    locking reads, which see the latest commit instead of the transaction snapshot.
    A join or household creation then waits on the FK check of the locked user row,
    so it cannot slip in between this decision and the delete.
    """
    if not members:
        return []
    if lock:
        cursor.execute(
            f"SELECT id FROM app_user WHERE id IN ({_marks(members)}) "  # noqa: S608
            "ORDER BY id FOR UPDATE",
            tuple(members),
        )
    elsewhere: set[str] = set()
    for table, column in _USER_REFERENCES:
        cursor.execute(
            f"SELECT {column} FROM {table} "  # noqa: S608
            f"WHERE {column} IN ({_marks(members)}) "
            f"AND household_id NOT IN ({_marks(household_ids)})" + (" FOR SHARE" if lock else ""),
            (*members, *household_ids),
        )
        elsewhere.update(row[0] for row in cursor.fetchall())
    return sorted(set(members) - elsewhere)


def delete_household_rows(cursor, household_id: str, found: dict) -> dict[str, int]:
    scope = _scope(household_id, found["jobs"], found["plans"], found["items"])
    deleted = {}
    for table, column, kind in HOUSEHOLD_TABLES:
        ids = scope[kind]
        if not ids:
            deleted[table] = 0
            continue
        cursor.execute(
            f"DELETE FROM {table} WHERE {column} IN ({_marks(ids)})",  # noqa: S608
            tuple(ids),
        )
        deleted[table] = cursor.rowcount
    cursor.execute(f"DELETE {_REPLAYS}", (household_id,))  # noqa: S608
    deleted[_REPLAY_ROWS] = cursor.rowcount
    return deleted


def delete_user_rows(cursor, user_ids: list[str]) -> dict[str, int]:
    deleted = {}
    for table, where in USER_TABLES:
        if not user_ids:
            deleted[table] = 0
            continue
        cursor.execute(
            f"DELETE FROM {table} WHERE {where.format(ids=_marks(user_ids))}",  # noqa: S608
            tuple(user_ids),
        )
        deleted[table] = cursor.rowcount
    return deleted


def purge(
    connection,
    household_ids: list[str],
    *,
    apply: bool,
    keep_users: bool = False,
    delete_object: Callable[[str], None] | None = None,
    delete_checkpoint: Callable[[str], None] | None = None,
) -> dict:
    """Plan (and with ``apply`` run) the purge. Returns counts for the report."""
    with closing(connection.cursor()) as cursor:
        found = {}
        for household_id in household_ids:
            cursor.execute("SELECT id FROM household WHERE id=%s", (household_id,))
            if cursor.fetchone() is None:
                raise PurgeRefused("household_not_found")
            found[household_id] = plan_household(cursor, household_id)
            _refuse_busy(found[household_id])
        members = sorted({user for item in found.values() for user in item["members"]})
        alone = [] if keep_users else users_left_alone(cursor, members, household_ids)
    report = {
        "applied": apply,
        "households": len(household_ids),
        "rows": {
            table: sum(item["rows"][table] for item in found.values())
            for table in (*(table for table, _, _ in HOUSEHOLD_TABLES), _REPLAY_ROWS)
        },
        "photo_objects": sum(len(item["object_keys"]) for item in found.values()),
        "checkpoint_threads": sum(len(item["jobs"]) for item in found.values()),
        "users_deleted": len(alone),
        "users_kept": len(members) - len(alone),
    }
    if not apply:
        return report
    if delete_object is None or delete_checkpoint is None:
        raise ValueError("apply needs object and checkpoint deleters")

    # Step 0: refuse work in flight and expire waiting jobs, committed on its own
    # so a rolled-back step 1 never revives a job whose checkpoint is gone.
    ordered = sorted(household_ids)  # one lock order for concurrent runs
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            for household_id in ordered:
                _lock_household(cursor, household_id)
                _refuse_busy(plan_household(cursor, household_id, lock=True))
                cursor.execute(_EXPIRE_WAITING, (household_id,))
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    # Step 1: one transaction held across the object and checkpoint deletes.
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            found = {}
            for household_id in ordered:
                _lock_household(cursor, household_id)
                found[household_id] = plan_household(cursor, household_id, lock=True)
                # A job created between the two steps may be waiting already.
                _refuse_busy(found[household_id], waiting_too=True)
            for item in found.values():
                for key in item["object_keys"]:
                    delete_object(key)
                for job_id in item["jobs"]:
                    delete_checkpoint(job_id)
            deleted: dict[str, int] = {}
            members_now: set[str] = set()
            for household_id in ordered:
                for table, count in delete_household_rows(
                    cursor, household_id, found[household_id]
                ).items():
                    deleted[table] = deleted.get(table, 0) + count
                members_now.update(found[household_id]["members"])
            # Decided again with the user rows locked: a member may have joined or
            # created another household since the preview, and deleting that login
            # would break its FK.
            alone = (
                []
                if keep_users
                else users_left_alone(cursor, sorted(members_now), household_ids, lock=True)
            )
            users = delete_user_rows(cursor, alone)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    report["rows"] = deleted
    report["photo_objects"] = sum(len(item["object_keys"]) for item in found.values())
    report["checkpoint_threads"] = sum(len(item["jobs"]) for item in found.values())
    report["user_rows"] = users
    report["users_deleted"] = len(alone)
    report["users_kept"] = len(members_now) - len(alone)
    return report


def _lock_household(cursor, household_id: str) -> None:
    cursor.execute(_EXISTS, (household_id,))
    if cursor.fetchone() is None:
        raise PurgeRefused("household_not_found")


def _refuse_busy(item: dict, *, waiting_too: bool = False) -> None:
    if item["active_jobs"] or (waiting_too and item["waiting_jobs"]):
        raise PurgeRefused("active_jobs")
    if item["busy_images"]:
        raise PurgeRefused("photos_in_progress")


def _household_ids(values: list[str]) -> list[str]:
    ids = []
    for value in values:
        ids.append(str(UUID(value)))
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate household id")
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--household", action="append", required=True, help="household UUID")
    parser.add_argument("--apply", action="store_true", help="delete (default: dry-run)")
    parser.add_argument("--keep-users", action="store_true", help="keep login rows of the members")
    args = parser.parse_args(argv)
    household_ids = _household_ids(args.household)

    delete_object = delete_checkpoint = None
    if args.apply:
        from app.tools.images.storage import photo_s3_client

        bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
        if not bucket:
            print(json.dumps({"error": "photo_bucket_missing"}))
            return 2
        s3 = photo_s3_client()

        from botocore.exceptions import BotoCoreError, ClientError

        def delete_object(key: str) -> None:
            try:
                s3.delete_object(Bucket=bucket, Key=key)
            except (BotoCoreError, ClientError):
                # botocore messages carry the request URL, which holds the key.
                raise PurgeRefused("photo_delete_failed") from None

        def delete_checkpoint(job_id: str) -> None:
            with open_mysql_checkpointer() as saver:
                saver.delete_thread(job_id)

    try:
        with open_mysql() as connection:
            report = purge(
                connection,
                household_ids,
                apply=args.apply,
                keep_users=args.keep_users,
                delete_object=delete_object,
                delete_checkpoint=delete_checkpoint,
            )
    except PurgeRefused as error:
        print(json.dumps({"error": str(error)}))
        return 1
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
