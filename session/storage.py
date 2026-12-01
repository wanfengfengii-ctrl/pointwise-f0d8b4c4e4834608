from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str, **details):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


def open_database(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def write_transaction(db: sqlite3.Connection) -> Iterator[None]:
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize_database(
    path: str | Path, builders: Iterable[Callable[[sqlite3.Connection], None]]
) -> None:
    with closing(open_database(path)) as db, write_transaction(db):
        for create_tables in builders:
            create_tables(db)


def valid_identifier(value: object) -> bool:
    return type(value) is int and 0 < value <= 2**63 - 1
