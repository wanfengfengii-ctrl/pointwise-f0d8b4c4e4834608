from dataclasses import dataclass, replace
import json
import sqlite3

from session.listing import read_session_context, resolve_session_part
from sound.holds import HoldChange, HoldReason, is_sounding

VOICE_ONSET = 'onset'
VOICE_CONTINUATION = 'continuation'


@dataclass(frozen=True)
class Voice:
    rehearsal_id: int
    voice_id: int
    part: str
    pitch: int
    beat: int
    reasons: frozenset[HoldReason]
    released_sequence: int | None = None
    ended_sequence: int | None = None
    kind: str = VOICE_ONSET

    @property
    def started_sequence(self) -> int:
        return self.voice_id

    def payload(self) -> dict:
        return {
            'voice_id': self.voice_id, 'part': self.part, 'pitch': self.pitch, 'beat': self.beat,
            'started_sequence': self.started_sequence, 'released_sequence': self.released_sequence,
            'ended_sequence': self.ended_sequence, 'reasons': sorted(self.reasons),
        }


def create_voice_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS voices (
            rehearsal_id INTEGER NOT NULL REFERENCES rehearsals(rehearsal_id),
            voice_id INTEGER NOT NULL,
            part TEXT NOT NULL,
            pitch TEXT NOT NULL,
            beat TEXT NOT NULL,
            reasons_json TEXT NOT NULL,
            released_sequence INTEGER,
            ended_sequence INTEGER,
            kind TEXT NOT NULL DEFAULT 'onset'
                CHECK (kind IN ('onset', 'continuation')),
            PRIMARY KEY (rehearsal_id, voice_id)
        )
    ''')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(voices)')}
    if 'kind' not in columns:
        db.execute("ALTER TABLE voices ADD COLUMN kind TEXT NOT NULL DEFAULT 'onset'")
    db.execute('''
        CREATE INDEX IF NOT EXISTS active_voices ON voices (rehearsal_id, voice_id)
        WHERE ended_sequence IS NULL
    ''')


def insert_voice(db: sqlite3.Connection, voice: Voice) -> None:
    db.execute('''
        INSERT INTO voices (rehearsal_id, voice_id, part, pitch, beat, reasons_json, kind)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (voice.rehearsal_id, voice.voice_id, voice.part, str(voice.pitch), str(voice.beat),
          json.dumps(sorted(voice.reasons)), voice.kind))


def _from_row(row: sqlite3.Row) -> Voice:
    columns = row.keys()
    kind = row['kind'] if 'kind' in columns else VOICE_ONSET
    return Voice(row['rehearsal_id'], row['voice_id'], row['part'], int(row['pitch']), int(row['beat']),
                 frozenset(HoldReason(reason) for reason in json.loads(row['reasons_json'])),
                 row['released_sequence'], row['ended_sequence'], kind)


def get_voice(db: sqlite3.Connection, rehearsal_id: int, voice_id: int) -> Voice | None:
    row = db.execute('SELECT * FROM voices WHERE rehearsal_id = ? AND voice_id = ?',
                     (rehearsal_id, voice_id)).fetchone()
    return _from_row(row) if row is not None else None


def apply_voice_change(
    db: sqlite3.Connection, voice: Voice, change: HoldChange, sequence: int
) -> Voice:
    if voice.voice_id != change.voice_id or voice.ended_sequence is not None:
        raise ValueError('hold change must reference a sounding voice')
    if change.added == (change.reason in voice.reasons):
        raise ValueError('hold change must change the voice reasons')
    reasons = voice.reasons | {change.reason} if change.added else voice.reasons - {change.reason}
    released = voice.released_sequence
    if change.reason is HoldReason.KEY and not change.added:
        released = sequence
    ended = None if is_sounding(reasons) else sequence
    db.execute('''
        UPDATE voices SET reasons_json = ?, released_sequence = ?, ended_sequence = ?
        WHERE rehearsal_id = ? AND voice_id = ?
    ''', (json.dumps(sorted(reasons)), released, ended, voice.rehearsal_id, voice.voice_id))
    return replace(voice, reasons=reasons, released_sequence=released, ended_sequence=ended)


def list_active_voices(db: sqlite3.Connection, rehearsal_id: int) -> tuple[Voice, ...]:
    rows = db.execute('''
        SELECT * FROM voices WHERE rehearsal_id = ? AND ended_sequence IS NULL ORDER BY voice_id
    ''', (rehearsal_id,))
    return tuple(_from_row(row) for row in rows)


def list_performance_voices(db: sqlite3.Connection, rehearsal_id: int) -> tuple[Voice, ...]:
    rows = db.execute('SELECT * FROM voices WHERE rehearsal_id = ? ORDER BY voice_id', (rehearsal_id,))
    return tuple(_from_row(row) for row in rows)


def get_voices(db: sqlite3.Connection, rehearsal_id: int, part: str | None = None) -> tuple[Voice, ...]:
    context = read_session_context(db, rehearsal_id)
    if part is not None:
        resolve_session_part(context, part)
    return tuple(voice for voice in list_active_voices(db, rehearsal_id)
                 if part is None or voice.part == part)
