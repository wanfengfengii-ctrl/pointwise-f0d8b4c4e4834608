from dataclasses import asdict, dataclass, field
import json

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


_ALLOWED_KINDS = ('key_down', 'key_up', 'pedal', 'carry_out', 'carry_in')
_CREATE_SQL = '''
        CREATE TABLE IF NOT EXISTS source_events (
            rehearsal_id INTEGER NOT NULL REFERENCES rehearsals(rehearsal_id),
            sequence INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('key_down', 'key_up', 'pedal', 'carry_out', 'carry_in')),
            voice_id INTEGER,
            operation_id TEXT,
            changes_json TEXT NOT NULL,
            data_json TEXT NOT NULL,
            PRIMARY KEY (rehearsal_id, sequence),
            UNIQUE (rehearsal_id, operation_id),
            CHECK ((kind = 'pedal' AND operation_id IS NOT NULL AND voice_id IS NULL)
                OR (kind <> 'pedal' AND operation_id IS NULL AND voice_id IS NOT NULL))
        )
    '''


def create_journal_tables(db) -> None:
    db.execute(_CREATE_SQL)
    # Databases created before cross-rehearsal carries used a CHECK constraint that
    # only listed key/pedal events. Rebuild the table so the new kinds are allowed.
    schema = db.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'source_events'"
    ).fetchone()[0]
    if 'carry_out' not in schema:
        db.execute('ALTER TABLE source_events RENAME TO source_events_legacy')
        db.execute(_CREATE_SQL)
        db.execute('''
            INSERT INTO source_events
                (rehearsal_id, sequence, kind, voice_id, operation_id, changes_json, data_json)
            SELECT rehearsal_id, sequence, kind, voice_id, operation_id, changes_json, data_json
            FROM source_events_legacy
        ''')
        db.execute('DROP TABLE source_events_legacy')


def next_source_sequence(db, rehearsal_id: int) -> int:
    return db.execute(
        'SELECT COALESCE(MAX(sequence), 0) + 1 FROM source_events WHERE rehearsal_id = ?',
        (rehearsal_id,),
    ).fetchone()[0]


def append_source_event(db, event: SourceEvent) -> None:
    if event.kind not in _ALLOWED_KINDS:
        raise ValueError('unknown source event kind')
    db.execute('''
        INSERT INTO source_events
            (rehearsal_id, sequence, kind, voice_id, operation_id, changes_json, data_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        event.rehearsal_id, event.sequence, event.kind, event.voice_id, event.operation_id,
        json.dumps([asdict(change) for change in event.changes]), json.dumps(event.data),
    ))


def _from_row(row) -> SourceEvent:
    changes = tuple(
        HoldChange(change['voice_id'], HoldReason(change['reason']), change['added'])
        for change in json.loads(row['changes_json'])
    )
    return SourceEvent(row['rehearsal_id'], row['sequence'], row['kind'], row['voice_id'],
                       row['operation_id'], changes, json.loads(row['data_json']))


def read_source_events(db, rehearsal_id: int) -> tuple[SourceEvent, ...]:
    rows = db.execute('SELECT * FROM source_events WHERE rehearsal_id = ? ORDER BY sequence',
                      (rehearsal_id,))
    return tuple(_from_row(row) for row in rows)


def find_pedal_event(db, rehearsal_id: int, operation_id: str) -> SourceEvent | None:
    row = db.execute('SELECT * FROM source_events WHERE rehearsal_id = ? AND operation_id = ?',
                     (rehearsal_id, operation_id)).fetchone()
    return _from_row(row) if row is not None else None
