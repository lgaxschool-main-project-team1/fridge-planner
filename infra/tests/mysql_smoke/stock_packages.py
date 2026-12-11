"""Prove per-package date isolation and versioning with the real MySQL schema."""

from contextlib import closing
from datetime import date
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.households.profiles import ProfileForbidden
from app.db.households.stock import StockVersionConflict, write_stock
from app.db.households.stock_packages import (
    StockIngredientNotFound,
    StockPackageEnded,
    read_stock_packages,
    write_stock_package,
)

homes = [str(uuid4()), str(uuid4())]
parent, member, first, second = [str(uuid4()) for _ in range(4)]
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.executemany("INSERT INTO app_user (id) VALUES (%s)", [(parent,), (member,)])
    for household in homes:
        cursor.execute("INSERT INTO household (id, display_name) VALUES (%s, 'CI')", (household,))
        cursor.executemany(
            "INSERT INTO household_membership (household_id, user_id, role) VALUES (%s, %s, %s)",
            [(household, parent, "parent"), (household, member, "member")],
        )
        write_stock(
            connection,
            household_id=household,
            user_id=parent,
            ingredient_id="egg",
            present=True,
            expected_version=0,
        )

    def save(package, version, kind, day, *, household=homes[0], actor=parent):
        return write_stock_package(
            connection,
            household_id=household,
            user_id=actor,
            ingredient_id="egg",
            package_id=package,
            expected_version=version,
            barcode="08801791000055",
            report_number=None,
            label_kind=kind,
            label_date=day,
        )

    day = date(2026, 12, 31)
    saved = save(first, 0, "use_by", day)
    assert save(first, 0, "use_by", day) == saved
    later = date(2027, 1, 3)
    save(second, 0, "sell_by", later)
    assert read_stock_packages(connection, homes[1], "egg") == []
    save(first, 0, None, None, household=homes[1])
    try:
        save(first, 0, "sell_by", later)
    except StockVersionConflict:
        pass
    else:
        raise AssertionError("stale write was accepted")
    try:
        save(first, 1, None, None, actor=member)
    except ProfileForbidden:
        pass
    else:
        raise AssertionError("member changed a package")
    try:
        read_stock_packages(connection, homes[0], "missing")
    except StockIngredientNotFound:
        pass
    else:
        raise AssertionError("unregistered stock was accepted")

    cleared = save(first, 1, None, None)
    assert cleared["label"] is None and cleared["version"] == 2
    packages = {
        item["package_id"]: item for item in read_stock_packages(connection, homes[0], "egg")
    }
    assert packages[second]["label"] == {"kind": "sell_by", "date": later}
    assert packages[first] == cleared
    cursor.execute(
        "SELECT present, version FROM household_ingredient_stock "
        "WHERE household_id=%s AND ingredient_id='egg'",
        (homes[0],),
    )
    assert cursor.fetchone() == (1, 1)

    # A parent's "없어요" ends every package; buying it again starts with no old dates.
    for present, version in ((False, 1), (True, 2)):
        write_stock(
            connection,
            household_id=homes[0],
            user_id=parent,
            ingredient_id="egg",
            present=present,
            expected_version=version,
        )
        assert read_stock_packages(connection, homes[0], "egg") == []
    assert read_stock_packages(connection, homes[1], "egg") != []
    # A late retry of the package's first save must not bring the old date back.
    try:
        save(second, 0, "sell_by", later)
    except StockPackageEnded:
        pass
    else:
        raise AssertionError("an ended package was recreated")
    cursor.execute(
        "SELECT label_kind, ended_at IS NOT NULL FROM household_stock_package "
        "WHERE household_id=%s AND package_id=%s",
        (homes[0], second),
    )
    assert cursor.fetchone() == (None, 1)
    renewed = save(str(uuid4()), 0, "use_by", later)
    assert read_stock_packages(connection, homes[0], "egg") == [renewed]
print(
    "MySQL stock packages: independent labels, replay, scope, stale update, clear, "
    "absent-stock end and ended-package retry verified."
)
