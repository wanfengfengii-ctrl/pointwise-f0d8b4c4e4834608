from dataclasses import dataclass
import json
import sqlite3

from score.parts import find_part
from session.lifecycle import get_session
from session.listing import read_session_context
from session.storage import ServiceError, valid_identifier, write_transaction
from sound.holds import HoldChange, HoldReason
from sound.journal import SourceEvent, append_source_event, next_source_sequence
from sound.pedals import read_pedal_state
from sound.voices import VOICE_CONTINUATION, Voice, get_voice, insert_voice


@dataclass(frozen=True)
class CarryRequest:
    carry_id: str
    voice_id: int
    target_rehearsal_id: int
    target_part: str
    target_beat: int

    @staticmethod
    def parse(raw: dict) -> 'CarryRequest':
        carry_id = raw['carry_id']
        target_part = raw['target_part']
        voice_id = raw['voice_id']
        target_rehearsal_id = raw['target_rehearsal_id']
        target_beat = raw['target_beat']
        if not isinstance(carry_id, str) or not carry_id.strip():
            raise ValueError('carry_id must be a nonempty string')
        if not isinstance(target_part, str) or not target_part.strip():
            raise ValueError('target_part must be a nonempty string')
        if not valid_identifier(voice_id):
            raise ValueError('voice_id must be a positive integer identifier')
        if not valid_identifier(target_rehearsal_id):
            raise ValueError('target_rehearsal_id must be a positive integer identifier')
        if type(target_beat) is not int:
            raise ValueError('target_beat must be an integer')
        return CarryRequest(carry_id, voice_id, target_rehearsal_id, target_part, target_beat)


@dataclass(frozen=True)
class CarryReceipt:
    carry_id: str
    source_rehearsal_id: int
    source_voice_id: int
    source_sequence: int
    target_rehearsal_id: int
    target_voice_id: int
    target_sequence: int

    def payload(self) -> dict:
        return {
            'carry_id': self.carry_id,
            'source_rehearsal_id': self.source_rehearsal_id,
            'source_voice_id': self.source_voice_id,
            'source_sequence': self.source_sequence,
            'target_rehearsal_id': self.target_rehearsal_id,
            'target_voice_id': self.target_voice_id,
            'target_sequence': self.target_sequence,
        }


def create_carry_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS carry_transfers (
            source_rehearsal_id INTEGER NOT NULL REFERENCES rehearsals(rehearsal_id),
            carry_id TEXT NOT NULL,
            source_voice_id INTEGER NOT NULL,
            source_sequence INTEGER NOT NULL,
            target_rehearsal_id INTEGER NOT NULL REFERENCES rehearsals(rehearsal_id),
            target_voice_id INTEGER NOT NULL,
            target_sequence INTEGER NOT NULL,
            request_json TEXT NOT NULL,
            receipt_json TEXT NOT NULL,
            PRIMARY KEY (source_rehearsal_id, carry_id)
        )
    ''')


def _find_record(
    db: sqlite3.Connection, source_rehearsal_id: int, carry_id: str
) -> tuple[CarryRequest, CarryReceipt] | None:
    row = db.execute(
        'SELECT request_json, receipt_json FROM carry_transfers '
        'WHERE source_rehearsal_id = ? AND carry_id = ?',
        (source_rehearsal_id, carry_id),
    ).fetchone()
    if row is None:
        return None
    request = CarryRequest(**json.loads(row['request_json']))
    receipt = CarryReceipt(**json.loads(row['receipt_json']))
    return request, receipt


def find_carry_for_voice(
    db: sqlite3.Connection, source_rehearsal_id: int, source_voice_id: int
) -> CarryReceipt | None:
    row = db.execute(
        'SELECT receipt_json FROM carry_transfers '
        'WHERE source_rehearsal_id = ? AND source_voice_id = ?',
        (source_rehearsal_id, source_voice_id),
    ).fetchone()
    return CarryReceipt(**json.loads(row['receipt_json'])) if row is not None else None


def list_incoming_carries(db: sqlite3.Connection, target_rehearsal_id: int) -> tuple[CarryReceipt, ...]:
    rows = db.execute(
        'SELECT receipt_json FROM carry_transfers WHERE target_rehearsal_id = ? '
        'ORDER BY target_sequence',
        (target_rehearsal_id,),
    )
    return tuple(CarryReceipt(**json.loads(row['receipt_json'])) for row in rows)


def _carry_out_source(db: sqlite3.Connection, voice: Voice, sequence: int) -> None:
    # The source keeps no hold reason after the transfer, but never records a
    # physical key release: released_sequence stays untouched.
    db.execute('''
        UPDATE voices SET reasons_json = ?, ended_sequence = ?
        WHERE rehearsal_id = ? AND voice_id = ?
    ''', (json.dumps([]), sequence, voice.rehearsal_id, voice.voice_id))


def carry_note(
    db: sqlite3.Connection, source_rehearsal_id: int, request: CarryRequest
) -> CarryReceipt:
    with write_transaction(db):
        stored = _find_record(db, source_rehearsal_id, request.carry_id)
        if stored is not None:
            original, receipt = stored
            if original != request:
                raise ServiceError(409, 'operation_conflict',
                                   'Carry was already accepted with different parameters')
            return receipt

        source = get_session(db, source_rehearsal_id)
        if source.status == 'closed':
            raise ServiceError(409, 'rehearsal_closed', 'Source rehearsal is already closed')
        target = get_session(db, request.target_rehearsal_id)
        if target.rehearsal_id == source.rehearsal_id:
            raise ServiceError(409, 'carry_same_rehearsal',
                               'A note cannot be carried within the same rehearsal')
        if target.status == 'closed':
            raise ServiceError(409, 'rehearsal_closed', 'Target rehearsal is already closed')

        target_context = read_session_context(db, target.rehearsal_id)
        target_part = find_part(target_context.score.parts, request.target_part)
        if target_part is None:
            raise ServiceError(404, 'part_not_found',
                               'Target part does not exist in the target score')
        assigned_parts = {assignment.part for assignment in target.assignments}
        if target_part.name not in assigned_parts:
            raise ServiceError(409, 'part_not_assigned',
                               'Target part has no assigned student in the target rehearsal')

        voice = get_voice(db, source_rehearsal_id, request.voice_id)
        if voice is None:
            raise ServiceError(404, 'voice_not_found', 'Source voice does not exist')
        if voice.kind == VOICE_CONTINUATION:
            raise ServiceError(409, 'voice_is_continuation',
                               'A continuation voice cannot be carried again')
        if voice.ended_sequence is not None:
            raise ServiceError(409, 'voice_not_active', 'Source key is no longer held')
        if HoldReason.KEY not in voice.reasons:
            raise ServiceError(409, 'key_already_released', 'Source key has already been released')
        if not target_part.contains(voice.pitch):
            raise ServiceError(409, 'pitch_out_of_range',
                               'Source pitch does not fit the target part range')

        source_sequence = next_source_sequence(db, source_rehearsal_id)
        target_sequence = next_source_sequence(db, target.rehearsal_id)

        source_changes = tuple(
            HoldChange(voice.voice_id, reason, False)
            for reason in sorted(voice.reasons)
        )
        _carry_out_source(db, voice, source_sequence)
        append_source_event(db, SourceEvent(
            source_rehearsal_id, source_sequence, 'carry_out', voice_id=voice.voice_id,
            changes=source_changes,
            data={'part': voice.part, 'pitch': voice.pitch, 'beat': voice.beat,
                  'carry_id': request.carry_id,
                  'target_rehearsal_id': target.rehearsal_id, 'target_voice_id': target_sequence},
        ))

        target_reasons = {HoldReason.KEY}
        target_pedals = read_pedal_state(db, target.rehearsal_id)
        if target_pedals.ordinary:
            target_reasons.add(HoldReason.ORDINARY)
        # A selective pedal already down keeps its current capture list and does
        # not lock the continuation until it is released and pressed again.
        target_voice = Voice(
            target.rehearsal_id, target_sequence, target_part.name, voice.pitch,
            request.target_beat, frozenset(target_reasons), kind=VOICE_CONTINUATION,
        )
        target_changes = tuple(
            HoldChange(target_voice.voice_id, reason, True)
            for reason in sorted(target_voice.reasons)
        )
        insert_voice(db, target_voice)
        append_source_event(db, SourceEvent(
            target.rehearsal_id, target_sequence, 'carry_in', voice_id=target_voice.voice_id,
            changes=target_changes,
            data={'part': target_part.name, 'pitch': voice.pitch, 'beat': request.target_beat,
                  'carry_id': request.carry_id, 'source_rehearsal_id': source_rehearsal_id,
                  'source_voice_id': voice.voice_id},
        ))

        receipt = CarryReceipt(
            request.carry_id, source_rehearsal_id, voice.voice_id, source_sequence,
            target.rehearsal_id, target_voice.voice_id, target_sequence,
        )
        db.execute('''
            INSERT INTO carry_transfers
                (source_rehearsal_id, carry_id, source_voice_id, source_sequence,
                 target_rehearsal_id, target_voice_id, target_sequence,
                 request_json, receipt_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (source_rehearsal_id, request.carry_id, voice.voice_id, source_sequence,
              target.rehearsal_id, target_voice.voice_id, target_sequence,
              json.dumps(request.__dict__), json.dumps(receipt.__dict__)))
        return receipt
