from dataclasses import dataclass
import sqlite3

from session.lifecycle import require_open_session
from session.listing import read_session_context, resolve_session_part
from session.storage import ServiceError, valid_identifier, write_transaction
from sound.carry import find_carry_for_voice
from sound.holds import HoldChange, HoldReason, remove_hold_reason
from sound.journal import SourceEvent, append_source_event, next_source_sequence
from sound.pedals import read_pedal_state
from sound.voices import (VOICE_CONTINUATION, Voice, apply_voice_change, get_voice,
                          insert_voice, list_active_voices)


@dataclass(frozen=True)
class KeyEvent:
    action: str
    part: str
    pitch: int
    beat: int
    voice_id: int | None = None


@dataclass(frozen=True)
class KeyEventResult:
    voice_id: int
    sequence: int
    voices: tuple[Voice, ...]
    rehearsal_id: int | None = None

    def payload(self) -> dict:
        payload = {'voice_id': self.voice_id, 'sequence': self.sequence,
                   'voices': [voice.payload() for voice in self.voices]}
        if self.rehearsal_id is not None:
            payload['rehearsal_id'] = self.rehearsal_id
        return payload


def key_event(db: sqlite3.Connection, rehearsal_id: int, event: KeyEvent) -> KeyEventResult:
    if event.action not in ('down', 'up') or type(event.beat) is not int or type(event.pitch) is not int:
        raise ValueError('key action must be down/up and beat and pitch must be integers')
    if event.action == 'down' and event.voice_id is not None:
        raise ValueError('down allocates its own voice_id')
    if event.action == 'up' and not valid_identifier(event.voice_id):
        raise ValueError('up requires a positive voice_id')

    if event.action == 'down':
        context = read_session_context(db, rehearsal_id)
        part = resolve_session_part(context, event.part)
        if not part.contains(event.pitch):
            raise ValueError('pitch is outside the voice part range')
        return _press(db, rehearsal_id, part, event)

    # Look up the voice first: a carried original key is still releasable through
    # the source rehearsal even after that rehearsal has been closed.
    voice = get_voice(db, rehearsal_id, event.voice_id)
    if voice is None:
        raise ServiceError(409, 'invalid_key_release', 'No matching held key for this voice')
    if (voice.part, voice.pitch) != (event.part, event.pitch):
        raise ServiceError(409, 'invalid_key_release', 'No matching held key for this voice')
    source_context = read_session_context(db, rehearsal_id)
    source_part = resolve_session_part(source_context, event.part)
    if not source_part.contains(event.pitch):
        raise ServiceError(409, 'invalid_key_release', 'Pitch is outside the source part range')
    if voice.kind == VOICE_CONTINUATION:
        # The local continuation id is not a release address; only the original
        # key may be released, and only through the source rehearsal.
        raise ServiceError(409, 'invalid_key_release',
                           'A continuation voice cannot be released directly')

    receipt = find_carry_for_voice(db, rehearsal_id, event.voice_id)
    if receipt is not None:
        return _forward_carried_release(db, receipt, event)

    with write_transaction(db):
        require_open_session(db, rehearsal_id)
        change = remove_hold_reason(voice.voice_id, voice.reasons, HoldReason.KEY)
        if change is None:
            raise ServiceError(409, 'invalid_key_release', 'This key is already released')
        sequence = next_source_sequence(db, rehearsal_id)
        apply_voice_change(db, voice, change, sequence)
        append_source_event(db, SourceEvent(
            rehearsal_id, sequence, 'key_up', voice_id=voice.voice_id, changes=(change,),
            data={'part': source_part.name, 'pitch': event.pitch, 'beat': event.beat},
        ))
        return KeyEventResult(voice.voice_id, sequence, list_active_voices(db, rehearsal_id))


def _press(db, rehearsal_id, part, event: KeyEvent) -> KeyEventResult:
    with write_transaction(db):
        require_open_session(db, rehearsal_id)
        sequence = next_source_sequence(db, rehearsal_id)
        reasons = [HoldReason.KEY]
        if read_pedal_state(db, rehearsal_id).ordinary:
            reasons.append(HoldReason.ORDINARY)
        voice = Voice(rehearsal_id, sequence, part.name, event.pitch, event.beat,
                      frozenset(reasons))
        changes = tuple(HoldChange(voice.voice_id, reason, True) for reason in reasons)
        insert_voice(db, voice)
        append_source_event(db, SourceEvent(
            rehearsal_id, sequence, 'key_down', voice_id=voice.voice_id, changes=changes,
            data={'part': part.name, 'pitch': event.pitch, 'beat': event.beat},
        ))
        return KeyEventResult(voice.voice_id, sequence, list_active_voices(db, rehearsal_id))


def _forward_carried_release(
    db, receipt, event: KeyEvent
) -> KeyEventResult:
    with write_transaction(db):
        # The target must still be open: once closed it cannot accept new facts.
        require_open_session(db, receipt.target_rehearsal_id)
        target_context = read_session_context(db, receipt.target_rehearsal_id)
        target_voice = get_voice(db, receipt.target_rehearsal_id, receipt.target_voice_id)
        if target_voice is None or target_voice.kind != VOICE_CONTINUATION:
            raise ServiceError(409, 'invalid_key_release', 'Continuation voice no longer exists')
        # The release is addressed by the original key's part/pitch; the target
        # part name can differ, so the continuation carries its own target part.
        target_part = resolve_session_part(target_context, target_voice.part)
        if not target_part.contains(event.pitch):
            raise ServiceError(409, 'invalid_key_release',
                               'Pitch is outside the target part range')
        if target_voice.pitch != event.pitch:
            raise ServiceError(409, 'invalid_key_release', 'No matching held key for this voice')
        change = remove_hold_reason(target_voice.voice_id, target_voice.reasons, HoldReason.KEY)
        if change is None:
            raise ServiceError(409, 'invalid_key_release', 'This key is already released')
        sequence = next_source_sequence(db, receipt.target_rehearsal_id)
        apply_voice_change(db, target_voice, change, sequence)
        append_source_event(db, SourceEvent(
            receipt.target_rehearsal_id, sequence, 'key_up', voice_id=target_voice.voice_id,
            changes=(change,),
            data={'part': target_part.name, 'pitch': event.pitch, 'beat': event.beat},
        ))
        voices = list_active_voices(db, receipt.target_rehearsal_id)
    return KeyEventResult(target_voice.voice_id, sequence, voices,
                          rehearsal_id=receipt.target_rehearsal_id)
