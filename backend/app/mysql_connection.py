import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pymysql
from pymysql.connections import Connection


@contextmanager
def open_local_mysql() -> Iterator[Connection]:
    """Open a connection to the local MySQL test database."""
    password_path = Path(os.environ["ONEEAT_TEST_MYSQL_PASSWORD_FILE"])
    password = password_path.read_text(encoding="utf-8").rstrip("\r\n")
    if not password:
        raise ValueError("MySQL password file is empty")

    connection = pymysql.connect(
        host="127.0.0.1",
        port=int(os.environ.get("ONEEAT_TEST_MYSQL_PORT", "3306")),
        user=os.environ["ONEEAT_TEST_MYSQL_USER"],
        password=password,
        database=os.environ["ONEEAT_TEST_MYSQL_DATABASE"],
        charset="utf8mb4",
        connect_timeout=5,
        read_timeout=5,
        write_timeout=5,
        autocommit=True,
    )
    try:
        yield connection
    finally:
        connection.close()
