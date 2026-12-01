from dataclasses import asdict, dataclass
import json
import sqlite3

from score.expectations import ExpectedOnset, build_expectations
from score.parts import ScorePart, validate_parts
from score.phrase import PhraseNote, validate_phrase
from session.storage import ServiceError, valid_identifier, write_transaction


@dataclass(frozen=True)
class ScoreVersion:
    score_version: int
    parts: tuple[ScorePart, ...]
    notes: tuple[PhraseNote, ...]
    expectations: tuple[ExpectedOnset, ...]

    def payload(self) -> dict:
        return {
            'score_version': self.score_version,
            'parts': [asdict(part) for part in self.parts],
            'notes': [asdict(note) for note in self.notes],
            'expectations': [asdict(onset) for onset in self.expectations],
        }


def create_score_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS score_versions (
            score_version INTEGER PRIMARY KEY,
            score_json TEXT NOT NULL
        )
    ''')


def put_score(db: sqlite3.Connection, parts: object, notes: object) -> ScoreVersion:
    validated_parts = validate_parts(parts)
    validated_notes = validate_phrase(notes, validated_parts)
    expectations = build_expectations(validated_parts, validated_notes)
    score = ScoreVersion(0, validated_parts, validated_notes, expectations)
    payload = score.payload()
    del payload['score_version']
    with write_transaction(db):
        inserted = db.execute(
            'INSERT INTO score_versions (score_json) VALUES (?)', (json.dumps(payload),)
        )
        return ScoreVersion(inserted.lastrowid, validated_parts, validated_notes, expectations)


def get_score_version(db: sqlite3.Connection, score_version: int) -> ScoreVersion:
    if not valid_identifier(score_version):
        raise ValueError('score_version must be a positive integer identifier')
    row = db.execute(
        'SELECT score_json FROM score_versions WHERE score_version = ?', (score_version,)
    ).fetchone()
    if row is None:
        raise ServiceError(404, 'score_not_found', 'Score version does not exist')
    payload = json.loads(row['score_json'])
    return ScoreVersion(
        score_version,
        tuple(ScorePart(**part) for part in payload['parts']),
        tuple(PhraseNote(**note) for note in payload['notes']),
        tuple(ExpectedOnset(**onset) for onset in payload['expectations']),
    )
