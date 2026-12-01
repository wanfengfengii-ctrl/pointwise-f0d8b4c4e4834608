import sqlite3

from score.revisions import get_score_version
from session.assignment import validate_assignments
from session.lifecycle import insert_open_session
from session.listing import SessionContext
from session.storage import write_transaction


def open_session(db: sqlite3.Connection, score_version: int, assignments: object) -> SessionContext:
    with write_transaction(db):
        score = get_score_version(db, score_version)
        fixed_assignments = validate_assignments(assignments, score.parts)
        rehearsal = insert_open_session(db, score_version, fixed_assignments)
        return SessionContext(rehearsal, score)
