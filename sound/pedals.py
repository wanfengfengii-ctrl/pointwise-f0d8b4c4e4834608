from dataclasses import dataclass
import sqlite3

from session.lifecycle import require_open_session
from session.storage import ServiceError, write_transaction
from sound.holds import HoldChange, HoldReason, add_hold_reason, remove_hold_reason
from sound.journal import SourceEvent, append_source_event, find_pedal_event, next_source_sequence
from sound.voices import apply_voice_change, list_active_voices


@dataclass(frozen=True)
class PedalState:
    ordinary: bool = False
    selective: bool = False

    def is_down(self, pedal: str) -> bool:
        return self.ordinary if pedal == 'ordinary' else self.selective


@dataclass(frozen=True)
class PedalAcceptance:
    rehearsal_id: int
    operation_id: str
    pedal: str
    action: str
    source_sequence: int
    locked_voice_ids: tuple[int, ...]


def create_pedal_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS pedal_positions (
            rehearsal_id INTEGER NOT NULL REFERENCES rehearsals(rehearsal_id),
            pedal TEXT NOT NULL CHECK (pedal IN ('ordinary', 'selective')),
            is_down INTEGER NOT NULL CHECK (is_down IN (0, 1)),
            PRIMARY KEY (rehearsal_id, pedal)
        )
    ''')


def read_pedal_state(db: sqlite3.Connection, rehearsal_id: int) -> PedalState:
    rows = db.execute('SELECT pedal, is_down FROM pedal_positions WHERE rehearsal_id = ?',
                      (rehearsal_id,))
    positions = {row['pedal']: bool(row['is_down']) for row in rows}
    return PedalState(positions.get('ordinary', False), positions.get('selective', False))


def _acceptance(event: SourceEvent) -> PedalAcceptance:
    return PedalAcceptance(event.rehearsal_id, event.operation_id, event.data['pedal'],
                           event.data['action'], event.sequence, tuple(event.data['locked_voice_ids']))


def find_pedal_acceptance(
    db: sqlite3.Connection, rehearsal_id: int, operation_id: str
) -> PedalAcceptance | None:
    event = find_pedal_event(db, rehearsal_id, operation_id)
    return _acceptance(event) if event is not None else None


def _move_pedal(
    db: sqlite3.Connection, rehearsal_id: int, pedal: str, down: bool, sequence: int
) -> tuple[tuple[HoldChange, ...], tuple[int, ...]]:
    reason = HoldReason(pedal)
    active = list_active_voices(db, rehearsal_id)
    already_down = read_pedal_state(db, rehearsal_id).is_down(pedal)
    if already_down == down:
        if down and reason is HoldReason.SELECTIVE:
            return (), tuple(voice.voice_id for voice in active if reason in voice.reasons)
        return (), ()

    changes = []
    for voice in active:
        if down:
            if HoldReason.KEY not in voice.reasons:
                continue
            change = add_hold_reason(voice.voice_id, voice.reasons, reason)
        else:
            change = remove_hold_reason(voice.voice_id, voice.reasons, reason)
        if change is not None:
            apply_voice_change(db, voice, change, sequence)
            changes.append(change)

    db.execute('''
        INSERT INTO pedal_positions (rehearsal_id, pedal, is_down) VALUES (?, ?, ?)
        ON CONFLICT (rehearsal_id, pedal) DO UPDATE SET is_down = excluded.is_down
    ''', (rehearsal_id, pedal, int(down)))
    locked = ()
    if down and reason is HoldReason.SELECTIVE:
        locked = tuple(change.voice_id for change in changes)
    return tuple(changes), locked


def accept_pedal_operation(
    db: sqlite3.Connection, rehearsal_id: int, operation_id: str, pedal: str, action: str
) -> PedalAcceptance:
    if pedal not in ('ordinary', 'selective') or action not in ('down', 'up'):
        raise ValueError('invalid pedal or action')
    with write_transaction(db):
        prior = find_pedal_acceptance(db, rehearsal_id, operation_id)
        if prior is not None:
            if (prior.pedal, prior.action) != (pedal, action):
                raise ServiceError(409, 'operation_conflict', 'Operation parameters differ')
            return prior
        require_open_session(db, rehearsal_id)
        sequence = next_source_sequence(db, rehearsal_id)
        changes, locked = _move_pedal(db, rehearsal_id, pedal, action == 'down', sequence)
        event = SourceEvent(
            rehearsal_id, sequence, 'pedal', operation_id=operation_id, changes=changes,
            data={'pedal': pedal, 'action': action, 'locked_voice_ids': locked},
        )
        append_source_event(db, event)
        return _acceptance(event)
