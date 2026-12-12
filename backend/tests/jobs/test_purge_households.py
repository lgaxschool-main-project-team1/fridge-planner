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
        "rows": {table: 0 for table, _, _ in purge.HOUSEHOLD_TABLES},
    }
    monkeypatch.setattr(purge, "plan_household", lambda cursor, hid: found)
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
