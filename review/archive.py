from dataclasses import asdict, dataclass
import json
import sqlite3

from session.lifecycle import get_session
from session.storage import ServiceError


@dataclass(frozen=True)
class FrozenReview:
    rehearsal_id: int
    score_version: int
    source_event_count: int
    assignments: list[dict]
    performances: list[dict]
    matched: list[dict]
    missing: list[dict]
    extra: list[dict]

    def payload(self) -> dict:
        return asdict(self)


def create_review_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS frozen_reviews (
            rehearsal_id INTEGER PRIMARY KEY REFERENCES rehearsals(rehearsal_id),
            review_json TEXT NOT NULL
        )
    ''')


def save_frozen_review(db: sqlite3.Connection, review: FrozenReview) -> None:
    db.execute('INSERT INTO frozen_reviews (rehearsal_id, review_json) VALUES (?, ?)',
               (review.rehearsal_id, json.dumps(review.payload())))


def find_frozen_review(db: sqlite3.Connection, rehearsal_id: int) -> FrozenReview | None:
    row = db.execute('SELECT review_json FROM frozen_reviews WHERE rehearsal_id = ?',
                     (rehearsal_id,)).fetchone()
    return FrozenReview(**json.loads(row['review_json'])) if row is not None else None


def get_review(db: sqlite3.Connection, rehearsal_id: int) -> FrozenReview:
    get_session(db, rehearsal_id)
    review = find_frozen_review(db, rehearsal_id)
    if review is None:
        raise ServiceError(409, 'review_not_ready', 'No frozen review exists for this rehearsal')
    return review
