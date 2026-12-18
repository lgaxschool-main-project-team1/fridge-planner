"""Store each package's parent-confirmed label without changing stock quantities."""

from contextlib import closing
from datetime import UTC, date

from pymysql.connections import Connection

from app.db.households.stock import StockVersionConflict, lock_parent_household


class StockIngredientNotFound(Exception):
    """No registered stock entry exists for this ingredient."""


class StockPackageEnded(Exception):
    """The package was ended by a parent's "없어요"; a new package needs a new UUID."""


_SELECT = """
SELECT package_id, barcode, report_number, label_kind, label_date, version, updated_at,
    ended_at
FROM household_stock_package
WHERE household_id = %s AND ingredient_id = %s
"""


def _package(row: tuple) -> dict:
    package, barcode, report, kind, day, version, updated_at, _ended = row
    return {
        "package_id": package,
        "barcode": barcode,
        "report_number": report,
        "label": {"kind": kind, "date": day} if kind is not None else None,
        "version": version,
        "updated_at": updated_at.replace(tzinfo=UTC),
    }


def _require_stock(cursor, household_id: str, ingredient_id: str, *, lock: bool = False) -> bool:
    # A write locks the stock row first, the same row ``write_stock`` upserts before it
    # deletes packages on "없어요". Package writes for one ingredient then run one at a
    # time and cannot interleave with that delete.
    cursor.execute(
        "SELECT present FROM household_ingredient_stock WHERE household_id=%s AND ingredient_id=%s"
        + (" FOR UPDATE" if lock else ""),
        (household_id, ingredient_id),
    )
    row = cursor.fetchone()
    if row is None:
        raise StockIngredientNotFound
    return bool(row[0])


def read_stock_packages(
    connection: Connection, household_id: str, ingredient_id: str
) -> list[dict]:
    with closing(connection.cursor()) as cursor:
        if not _require_stock(cursor, household_id, ingredient_id):
            # Absent stock has no packages, even if an older app version skipped the
            # "없어요" cleanup (rollback, docs/06).
            return []
        cursor.execute(
            _SELECT + " AND ended_at IS NULL ORDER BY package_id", (household_id, ingredient_id)
        )
        return [_package(row) for row in cursor.fetchall()]


def write_stock_package(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    ingredient_id: str,
    package_id: str,
    expected_version: int,
    barcode: str | None,
    report_number: str | None,
    label_kind: str | None,
    label_date: date | None,
) -> dict:
    scope = household_id, ingredient_id, package_id
    fields = barcode, report_number, label_kind, label_date
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            lock_parent_household(cursor, household_id, user_id)
            _require_stock(cursor, household_id, ingredient_id, lock=True)
            read_package = _SELECT + " AND package_id=%s"
            cursor.execute(read_package + " FOR UPDATE", scope)
            row = cursor.fetchone()
            if row is not None and row[7] is not None:
                raise StockPackageEnded
            version = row[5] if row else 0
            if expected_version != version and not (
                row and expected_version == version - 1 and row[1:5] == fields
            ):
                raise StockVersionConflict
            if not row or row[1:5] != fields:
                cursor.execute(
                    """
                    INSERT INTO household_stock_package (
                        household_id, ingredient_id, package_id, barcode, report_number,
                        label_kind, label_date, version, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(6)) AS new
                    ON DUPLICATE KEY UPDATE barcode=new.barcode, report_number=new.report_number,
                        label_kind=new.label_kind, label_date=new.label_date,
                        version=new.version, updated_at=new.updated_at
                    """,
                    (*scope, *fields, version + 1),
                )
                cursor.execute(read_package, scope)
                row = cursor.fetchone()
            package = _package(row)
        connection.commit()
        return package
    except Exception:
        connection.rollback()
        raise
