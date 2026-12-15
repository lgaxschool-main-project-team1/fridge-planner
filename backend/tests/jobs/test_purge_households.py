import re
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.jobs import purge_households as purge

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
# Tables with no household or user data.
NOT_HOUSEHOLD_DATA = {"kakao_login_nonce"}


def test_every_migrated_table_is_covered_by_the_purge():
    """A new table must be added to the purge (or the exception list) on purpose."""
    tables = set()
    for path in MIGRATIONS.glob("*.sql"):
        tables.update(re.findall(r"CREATE TABLE (\w+)", path.read_text()))
    covered = {table for table, _, _ in purge.HOUSEHOLD_TABLES}
    covered |= {table for table, _ in purge.USER_TABLES}
    assert tables - covered - NOT_HOUSEHOLD_DATA == set()


def test_household_rows_go_children_first():
    order = [table for table, _, _ in purge.HOUSEHOLD_TABLES]
    assert order[-2:] == ["household_membership", "household"]
    assert order.index("shopping_partner_request") < order.index("shopping_item")
    assert order.index("dinner_plan_child_job") < order.index("agent_job")
    assert order.index("monthly_report_job") < order.index("agent_job")
    assert order.index("dinner_label_declaration") < order.index("agent_job")
    assert order.index("household_recipe_stock_use") < order.index("dinner_plan")
    assert order.index("household_stock_package") < order.index("household_ingredient_stock")
    users = [table for table, _ in purge.USER_TABLES]
    assert users.index("auth_refresh_token") < users.index("auth_refresh_session")
    # Creation and acceptance replays have household_id '' and are found by user only.
    assert users[0] == "idempotency_record"
    assert users[-1] == "app_user"


def test_cli_rejects_bad_or_repeated_household_ids():
    with pytest.raises(ValueError):
        purge._household_ids(["not-a-uuid"])
    same = "8f2b3a52-4d39-4d8a-9a43-0c1d5c1b9f10"
    with pytest.raises(ValueError):
        purge._household_ids([same, same.upper()])


def test_apply_needs_both_deleters(monkeypatch):
    found = {
        "jobs": [],
        "plans": [],
        "items": [],
        "object_keys": [],
        "members": [],
        "active_jobs": 0,
        "busy_images": 0,
        "rows": {
            **{table: 0 for table, _, _ in purge.HOUSEHOLD_TABLES},
            purge._REPLAY_ROWS: 0,
        },
    }
    monkeypatch.setattr(purge, "plan_household", lambda cursor, hid, lock=False: found)
    cursor = Mock()
    cursor.fetchone.return_value = ("hid",)
    connection = Mock()
    connection.cursor.return_value = cursor
    report = purge.purge(connection, ["hid"], apply=False)
    assert report["applied"] is False
    connection.begin.assert_not_called()
    with pytest.raises(ValueError):
        purge.purge(connection, ["hid"], apply=True)
    connection.begin.assert_not_called()


def test_plate_photo_calendar_copy_is_deleted_even_without_a_stored_key():
    cursor = Mock()
    cursor.fetchall.side_effect = [
        [],  # jobs
        [],  # plans
        [],  # items
        [
            ("img1", "plate_after", "finalized", "orig/1", None),
            ("img2", "fridge", "stored", "orig/2", None),
        ],
        [],  # members
    ]
    cursor.fetchone.return_value = (0,)
    found = purge.plan_household(cursor, "hid")
    assert found["object_keys"] == sorted(
        ["orig/1", "orig/2", "images/hid/plate_after/img1/calendar"]
    )


def test_cli_reports_s3_failure_without_the_key(monkeypatch, capsys):
    from botocore.exceptions import EndpointConnectionError

    s3 = Mock()
    s3.delete_object.side_effect = EndpointConnectionError(
        endpoint_url="https://bucket.s3/images/secret-key"
    )
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "bucket")
    monkeypatch.setattr("app.tools.images.storage.photo_s3_client", lambda: s3)

    def fake_purge(connection, ids, *, delete_object, **kwargs):
        delete_object("images/secret-key")

    monkeypatch.setattr(purge, "purge", fake_purge)
    monkeypatch.setattr(
        purge, "open_mysql", lambda: Mock(__enter__=Mock(), __exit__=Mock(return_value=False))
    )
    code = purge.main(["--household", "8f2b3a52-4d39-4d8a-9a43-0c1d5c1b9f10", "--apply"])
    out = capsys.readouterr()
    assert code == 1
    assert "photo_delete_failed" in out.out
    assert "secret-key" not in out.out + out.err


def _plan(**overrides):
    found = {
        "jobs": ["job1"],
        "plans": [],
        "items": [],
        "object_keys": ["orig/1"],
        "members": [],
        "active_jobs": 0,
        "waiting_jobs": 0,
        "busy_images": 0,
        "rows": {
            **{table: 0 for table, _, _ in purge.HOUSEHOLD_TABLES},
            purge._REPLAY_ROWS: 0,
        },
    }
    return {**found, **overrides}


def test_objects_go_while_the_row_locks_are_held(monkeypatch):
    # #390 review: a crop or resume must not run between the object deletes and the
    # row delete, so both happen in the one locked transaction before its commit.
    events = []
    locked = []

    def plan(cursor, hid, *, lock=False):
        locked.append(lock)
        return _plan()

    monkeypatch.setattr(purge, "plan_household", plan)
    monkeypatch.setattr(purge, "users_left_alone", lambda *a, **k: [])
    monkeypatch.setattr(
        purge, "delete_household_rows", lambda *a: events.append("rows") or {"agent_job": 1}
    )
    monkeypatch.setattr(purge, "delete_user_rows", lambda *a: {})
    cursor = Mock()
    cursor.fetchone.return_value = ("hid",)
    connection = Mock()
    connection.cursor.return_value = cursor
    connection.begin.side_effect = lambda: events.append("begin")
    connection.commit.side_effect = lambda: events.append("commit")

    report = purge.purge(
        connection,
        ["hid"],
        apply=True,
        delete_object=lambda key: events.append("object"),
        delete_checkpoint=lambda job: events.append("checkpoint"),
    )
    assert events == ["begin", "commit", "begin", "object", "checkpoint", "rows", "commit"]
    assert locked == [False, True, True]
    assert report["photo_objects"] == 1 and report["checkpoint_threads"] == 1


def test_a_job_that_started_waiting_after_step_zero_is_refused(monkeypatch):
    plans = iter([_plan(), _plan(), _plan(waiting_jobs=1)])
    monkeypatch.setattr(purge, "plan_household", lambda cursor, hid, lock=False: next(plans))
    monkeypatch.setattr(purge, "users_left_alone", lambda *a, **k: [])
    cursor = Mock()
    cursor.fetchone.return_value = ("hid",)
    connection = Mock()
    connection.cursor.return_value = cursor
    deleted = []
    with pytest.raises(purge.PurgeRefused, match="active_jobs"):
        purge.purge(
            connection,
            ["hid"],
            apply=True,
            delete_object=deleted.append,
            delete_checkpoint=deleted.append,
        )
    assert deleted == []
    connection.rollback.assert_called_once()
