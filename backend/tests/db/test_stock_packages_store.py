"""Package label writes lock the stock row, then the package row (#368 review)."""

from datetime import UTC, date, datetime

import pytest

from app.db.households import stock_packages
from app.db.households.stock import StockVersionConflict

NOW = datetime(2026, 12, 11, 1, 0, tzinfo=UTC).replace(tzinfo=None)


class _Cursor:
    def __init__(self, package_row, present=True):
        self.sql: list[str] = []
        self._package_row = package_row
        self._present = present
        self._next = None

    def execute(self, sql, params=None):
        self.sql.append(" ".join(sql.split()))
        if "household_membership" in sql:
            self._next = ("parent",)
        elif "household_ingredient_stock" in sql:
            self._next = (self._present,)
        elif sql.lstrip().startswith("INSERT"):
            self._package_row = (params[2], *params[3:7], params[7], NOW, None)
            self._next = None
        else:
            self._next = self._package_row

    def fetchone(self):
        return self._next

    def close(self):
        pass


class _Connection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False
        self.rolled_back = False

    def begin(self):
        pass

    def cursor(self):
        return self._cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


def _write(connection, expected_version, day):
    return stock_packages.write_stock_package(
        connection,
        household_id="h1",
        user_id="u1",
        ingredient_id="tofu",
        package_id="p1",
        expected_version=expected_version,
        barcode=None,
        report_number=None,
        label_kind="use_by",
        label_date=day,
    )


def test_write_locks_stock_row_before_reading_the_package():
    cursor = _Cursor(None)
    connection = _Connection(cursor)

    package = _write(connection, 0, date(2026, 12, 14))

    stock_lock = next(i for i, s in enumerate(cursor.sql) if "household_ingredient_stock" in s)
    package_read = next(i for i, s in enumerate(cursor.sql) if "household_stock_package" in s)
    assert cursor.sql[stock_lock].endswith("FOR UPDATE")
    assert cursor.sql[package_read].endswith("FOR UPDATE")
    assert stock_lock < package_read
    assert package["version"] == 1
    assert connection.committed


def test_a_second_writer_with_the_old_version_gets_a_conflict():
    # After the lock, the second writer sees the first one's row (version 1).
    first = ("p1", None, None, "use_by", date(2026, 12, 14), 1, NOW, None)
    connection = _Connection(_Cursor(first))

    with pytest.raises(StockVersionConflict):
        _write(connection, 0, date(2026, 12, 16))
    assert connection.rolled_back


def test_reads_do_not_lock():
    cursor = _Cursor(None)
    cursor.fetchall = lambda: []

    assert stock_packages.read_stock_packages(_Connection(cursor), "h1", "tofu") == []
    assert not any(s.endswith("FOR UPDATE") for s in cursor.sql)


def test_a_late_first_save_cannot_recreate_a_package_ended_by_absent_stock():
    # The first PUT was stored, its response was lost, then the parent saved "없어요".
    ended = ("p1", None, None, None, None, 1, NOW, NOW)
    connection = _Connection(_Cursor(ended))

    with pytest.raises(stock_packages.StockPackageEnded):
        _write(connection, 0, date(2026, 12, 14))
    assert connection.rolled_back and not connection.committed


def test_absent_stock_lists_no_packages_and_ended_ones_are_filtered():
    cursor = _Cursor(None, present=False)
    cursor.fetchall = lambda: [("p1", None, None, "use_by", date(2026, 12, 14), 1, NOW, None)]
    assert stock_packages.read_stock_packages(_Connection(cursor), "h1", "tofu") == []

    cursor = _Cursor(None)
    cursor.fetchall = lambda: []
    stock_packages.read_stock_packages(_Connection(cursor), "h1", "tofu")
    assert "ended_at IS NULL" in cursor.sql[-1]
