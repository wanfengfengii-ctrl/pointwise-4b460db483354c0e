import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from os import PathLike


DatabasePath = str | PathLike[str]


class WorkshopError(Exception):
    status = 500

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class NotFound(WorkshopError):
    status = 404


class Conflict(WorkshopError):
    status = 409


def open_database(database: DatabasePath) -> sqlite3.Connection:
    connection = sqlite3.connect(database, isolation_level=None, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
    except BaseException:
        connection.close()
        raise
    return connection


@contextmanager
def _transaction(database: DatabasePath, begin: str) -> Iterator[sqlite3.Connection]:
    with closing(open_database(database)) as connection:
        connection.execute(begin)
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def read_transaction(database: DatabasePath):
    return _transaction(database, 'BEGIN')


def write_transaction(database: DatabasePath):
    return _transaction(database, 'BEGIN IMMEDIATE')
