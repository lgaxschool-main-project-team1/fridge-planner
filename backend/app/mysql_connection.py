"""MySQL connections for the API, Worker and job tools.

Settings come from ``ONEEAT_MYSQL_*`` environment variables:

- ``ONEEAT_MYSQL_HOST`` (default ``127.0.0.1``) and ``ONEEAT_MYSQL_PORT`` (default 3306)
- ``ONEEAT_MYSQL_USER``, ``ONEEAT_MYSQL_DATABASE``, ``ONEEAT_MYSQL_PASSWORD_FILE``
- ``ONEEAT_MYSQL_CA_FILE``: CA that signed the server certificate. When set, the
  connection uses TLS and checks both the certificate chain and the host name.
  A host other than loopback requires it, so credentials never cross the
  network in plain text.

Runtime processes use the DML-only ``fridge_runtime`` account. Schema changes
(SQL migrations, ``python -m app.mysql_checkpointer``) use the migration account.
"""

import os
import sys
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import pymysql
from pymysql.connections import Connection

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def mysql_settings(environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return keyword arguments for ``pymysql.connect`` from the environment."""
    env = os.environ if environ is None else environ
    host = env.get("ONEEAT_MYSQL_HOST", "127.0.0.1")
    port = int(env.get("ONEEAT_MYSQL_PORT", "3306"))
    if not 1 <= port <= 65535:
        raise ValueError("ONEEAT_MYSQL_PORT must be between 1 and 65535")

    password = Path(env["ONEEAT_MYSQL_PASSWORD_FILE"]).read_text(encoding="utf-8").rstrip("\r\n")
    if not password:
        raise ValueError("MySQL password file is empty")

    settings: dict[str, Any] = {
        "host": host,
        "port": port,
        "user": env["ONEEAT_MYSQL_USER"],
        "password": password,
        "database": env["ONEEAT_MYSQL_DATABASE"],
        "charset": "utf8mb4",
        "connect_timeout": 5,
        "read_timeout": 5,
        "write_timeout": 5,
        "autocommit": True,
    }

    ca_file = env.get("ONEEAT_MYSQL_CA_FILE", "")
    if ca_file:
        if not Path(ca_file).is_file():
            raise ValueError("MySQL CA certificate file is missing")
        settings.update(ssl_ca=ca_file, ssl_verify_cert=True, ssl_verify_identity=True)
    elif host not in _LOOPBACK:
        raise ValueError("ONEEAT_MYSQL_CA_FILE is required for a non-loopback MySQL host")
    return settings


@contextmanager
def open_mysql(environ: Mapping[str, str] | None = None) -> Iterator[Connection]:
    """Open one autocommit connection; callers start transactions explicitly."""
    connection = pymysql.connect(**mysql_settings(environ))
    try:
        yield connection
    finally:
        connection.close()


def check() -> str:
    """Connect once and confirm TLS is in use when a CA is configured."""
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute("SELECT 1")
        if cursor.fetchone() != (1,):
            raise RuntimeError("MySQL did not answer SELECT 1")
        cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        row = cursor.fetchone()
        cipher = row[1] if row else ""
    if os.environ.get("ONEEAT_MYSQL_CA_FILE") and not cipher:
        raise RuntimeError("MySQL connection is not encrypted")
    return cipher


if __name__ == "__main__":
    if sys.argv[1:] != ["check"]:
        sys.exit("usage: python -m app.mysql_connection check")
    try:
        cipher = check()
    except Exception as error:
        # Never print settings: they include file paths and the account name only,
        # but errors from the driver can echo connection details.
        sys.exit(f"MySQL check failed ({type(error).__name__}).")
    print(f"MySQL connection ok (TLS: {'yes' if cipher else 'no'}).")
