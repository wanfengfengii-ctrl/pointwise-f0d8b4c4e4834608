from dataclasses import asdict, dataclass, field
import json
import sqlite3

from sound.holds import HoldChange, HoldReason


@dataclass(frozen=True)
class SourceEvent:
    rehearsal_id: int
    sequence: int
    kind: str
    voice_id: int | None = None
    operation_id: str | None = None
    changes: tuple[HoldChange, ...] = ()
    data: dict = field(default_factory=dict)


def create_journal_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS source_events (
            rehearsal_id INTEGER NOT NULL REFERENCES rehearsals(rehearsal_id),
            sequence INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('key_down', 'key_up', 'pedal')),
            voice_id INTEGER,
            operation_id TEXT,
            changes_json TEXT NOT NULL,
            data_json TEXT NOT NULL,
            PRIMARY KEY (rehearsal_id, sequence),
            UNIQUE (rehearsal_id, operation_id),
            CHECK ((kind = 'pedal' AND operation_id IS NOT NULL AND voice_id IS NULL)
                OR (kind <> 'pedal' AND operation_id IS NULL AND voice_id IS NOT NULL))
        )
    ''')


def next_source_sequence(db: sqlite3.Connection, rehearsal_id: int) -> int:
    return db.execute(
        'SELECT COALESCE(MAX(sequence), 0) + 1 FROM source_events WHERE rehearsal_id = ?',
        (rehearsal_id,),
    ).fetchone()[0]


def append_source_event(db: sqlite3.Connection, event: SourceEvent) -> None:
    db.execute('''
        INSERT INTO source_events
            (rehearsal_id, sequence, kind, voice_id, operation_id, changes_json, data_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        event.rehearsal_id, event.sequence, event.kind, event.voice_id, event.operation_id,
        json.dumps([asdict(change) for change in event.changes]), json.dumps(event.data),
    ))


def _from_row(row: sqlite3.Row) -> SourceEvent:
    changes = tuple(
        HoldChange(change['voice_id'], HoldReason(change['reason']), change['added'])
        for change in json.loads(row['changes_json'])
    )
    return SourceEvent(row['rehearsal_id'], row['sequence'], row['kind'], row['voice_id'],
                       row['operation_id'], changes, json.loads(row['data_json']))


def read_source_events(db: sqlite3.Connection, rehearsal_id: int) -> tuple[SourceEvent, ...]:
    rows = db.execute('SELECT * FROM source_events WHERE rehearsal_id = ? ORDER BY sequence',
                      (rehearsal_id,))
    return tuple(_from_row(row) for row in rows)


def find_pedal_event(db: sqlite3.Connection, rehearsal_id: int, operation_id: str) -> SourceEvent | None:
    row = db.execute('SELECT * FROM source_events WHERE rehearsal_id = ? AND operation_id = ?',
                     (rehearsal_id, operation_id)).fetchone()
    return _from_row(row) if row is not None else None
