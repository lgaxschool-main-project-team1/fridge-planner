from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.mysql.pymysql import PyMySQLSaver

from .mysql_connection import open_local_mysql


@contextmanager
def open_mysql_checkpointer() -> Iterator[PyMySQLSaver]:
    """Open a saver for the lifetime of one local graph execution."""
    with open_local_mysql() as connection:
        yield PyMySQLSaver(connection)


def setup_mysql_checkpointer() -> None:
    """Apply checkpoint migrations using the configured migration account."""
    with open_mysql_checkpointer() as saver:
        saver.setup()


if __name__ == "__main__":
    setup_mysql_checkpointer()
