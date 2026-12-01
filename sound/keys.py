from dataclasses import dataclass
import sqlite3

from session.lifecycle import require_open_session
from session.listing import read_session_context, resolve_session_part
from session.storage import ServiceError, valid_identifier, write_transaction
from sound.holds import HoldChange, HoldReason, remove_hold_reason
from sound.journal import SourceEvent, append_source_event, next_source_sequence
from sound.pedals import read_pedal_state
from sound.voices import Voice, apply_voice_change, get_voice, insert_voice, list_active_voices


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

    def payload(self) -> dict:
        return {'voice_id': self.voice_id, 'sequence': self.sequence,
                'voices': [voice.payload() for voice in self.voices]}


def key_event(db: sqlite3.Connection, rehearsal_id: int, event: KeyEvent) -> KeyEventResult:
    if event.action not in ('down', 'up') or type(event.beat) is not int or type(event.pitch) is not int:
        raise ValueError('key action must be down/up and beat and pitch must be integers')
    if event.action == 'down' and event.voice_id is not None:
        raise ValueError('down allocates its own voice_id')
    if event.action == 'up' and not valid_identifier(event.voice_id):
        raise ValueError('up requires a positive voice_id')

    with write_transaction(db):
        require_open_session(db, rehearsal_id)
        context = read_session_context(db, rehearsal_id)
        part = resolve_session_part(context, event.part)
        if not part.contains(event.pitch):
            raise ValueError('pitch is outside the voice part range')
        if event.action == 'down':
            sequence = next_source_sequence(db, rehearsal_id)
            reasons = [HoldReason.KEY]
            if read_pedal_state(db, rehearsal_id).ordinary:
                reasons.append(HoldReason.ORDINARY)
            voice = Voice(rehearsal_id, sequence, part.name, event.pitch, event.beat, frozenset(reasons))
            changes = tuple(HoldChange(voice.voice_id, reason, True) for reason in reasons)
            insert_voice(db, voice)
        else:
            voice = get_voice(db, rehearsal_id, event.voice_id)
            if voice is None or (voice.part, voice.pitch) != (part.name, event.pitch):
                raise ServiceError(409, 'invalid_key_release', 'No matching held key for this voice')
            change = remove_hold_reason(voice.voice_id, voice.reasons, HoldReason.KEY)
            if change is None:
                raise ServiceError(409, 'invalid_key_release', 'This key is already released')
            sequence = next_source_sequence(db, rehearsal_id)
            changes = (change,)
            apply_voice_change(db, voice, change, sequence)
        append_source_event(db, SourceEvent(
            rehearsal_id, sequence, f'key_{event.action}', voice_id=voice.voice_id, changes=changes,
            data={'part': part.name, 'pitch': event.pitch, 'beat': event.beat},
        ))
        return KeyEventResult(voice.voice_id, sequence, list_active_voices(db, rehearsal_id))
