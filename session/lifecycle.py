from dataclasses import asdict, dataclass
import json
import sqlite3

from session.assignment import PartAssignment
from session.storage import ServiceError, valid_identifier


@dataclass(frozen=True)
class Rehearsal:
    rehearsal_id: int
    score_version: int
    assignments: tuple[PartAssignment, ...]
    status: str


def create_session_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS rehearsals (
            rehearsal_id INTEGER PRIMARY KEY,
            score_version INTEGER NOT NULL REFERENCES score_versions(score_version),
            assignments_json TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('open', 'closed'))
        )
    ''')


def insert_open_session(
    db: sqlite3.Connection, score_version: int, assignments: tuple[PartAssignment, ...]
) -> Rehearsal:
    cursor = db.execute(
        'INSERT INTO rehearsals (score_version, assignments_json, status) VALUES (?, ?, ?)',
        (score_version, json.dumps([asdict(item) for item in assignments]), 'open'),
    )
    return Rehearsal(cursor.lastrowid, score_version, assignments, 'open')


def get_session(db: sqlite3.Connection, rehearsal_id: int) -> Rehearsal:
    if not valid_identifier(rehearsal_id):
        raise ValueError('rehearsal_id must be a positive integer identifier')
    row = db.execute('SELECT * FROM rehearsals WHERE rehearsal_id = ?', (rehearsal_id,)).fetchone()
    if row is None:
        raise ServiceError(404, 'rehearsal_not_found', 'Rehearsal does not exist')
    assignments = tuple(PartAssignment(**item) for item in json.loads(row['assignments_json']))
    return Rehearsal(rehearsal_id, row['score_version'], assignments, row['status'])


def require_open_session(db: sqlite3.Connection, rehearsal_id: int) -> Rehearsal:
    rehearsal = get_session(db, rehearsal_id)
    if rehearsal.status == 'closed':
        raise ServiceError(409, 'rehearsal_closed', 'Rehearsal is already closed')
    return rehearsal


def mark_closed(db: sqlite3.Connection, rehearsal_id: int) -> None:
    updated = db.execute(
        'UPDATE rehearsals SET status = ? WHERE rehearsal_id = ? AND status = ?',
        ('closed', rehearsal_id, 'open'),
    )
    if updated.rowcount != 1:
        raise ServiceError(409, 'rehearsal_closed', 'Rehearsal is already closed')
