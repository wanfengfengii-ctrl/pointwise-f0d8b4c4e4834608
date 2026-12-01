from dataclasses import dataclass
import sqlite3

from console.reconcile import reconcile_pending_operations
from sound.holds import HoldReason
from sound.journal import SourceEvent, read_source_events
from sound.pedals import PedalState, read_pedal_state
from sound.voices import VOICE_CONTINUATION, Voice, list_performance_voices


@dataclass(frozen=True)
class CloseFacts:
    events: tuple[SourceEvent, ...]
    voices: tuple[Voice, ...]


@dataclass(frozen=True)
class CloseReadiness:
    blockers: tuple[str, ...]
    pending_operations: tuple[str, ...] = ()
    facts: CloseFacts | None = None


def _journal_agrees(facts: CloseFacts, positions: PedalState) -> bool:
    voices = {voice.voice_id: voice for voice in facts.voices}
    reasons: dict[int, set[HoldReason]] = {}
    releases = {}
    endings = {}
    pedals = {'ordinary': False, 'selective': False}
    for sequence, event in enumerate(facts.events, start=1):
        if event.sequence != sequence:
            return False
        if event.kind == 'pedal':
            pedals[event.data['pedal']] = event.data['action'] == 'down'
        elif event.kind == 'key_down':
            voice = voices.get(event.voice_id)
            if voice is None or voice.voice_id != sequence or voice.kind != 'onset':
                return False
            if (voice.part, voice.beat, voice.pitch) != (event.data['part'], event.data['beat'], event.data['pitch']):
                return False
            reasons[voice.voice_id] = set()
        elif event.kind == 'carry_in':
            voice = voices.get(event.voice_id)
            if voice is None or voice.voice_id != sequence or voice.kind != VOICE_CONTINUATION:
                return False
            if (voice.part, voice.beat, voice.pitch) != (event.data['part'], event.data['beat'], event.data['pitch']):
                return False
            reasons[voice.voice_id] = set()
        elif event.kind == 'carry_out':
            voice = voices.get(event.voice_id)
            if voice is None or voice.voice_id in endings:
                return False
            if (voice.part, voice.pitch) != (event.data['part'], event.data['pitch']):
                return False
            # The source records no physical key release for a carried note.
            if voice.voice_id in releases:
                return False
        else:
            voice = voices.get(event.voice_id)
            if voice is None or voice.voice_id in releases:
                return False
            if (voice.part, voice.pitch) != (event.data['part'], event.data['pitch']):
                return False
            releases[voice.voice_id] = sequence

        for change in event.changes:
            current = reasons.get(change.voice_id)
            if current is None or change.voice_id in endings or change.added == (change.reason in current):
                return False
            if change.added:
                current.add(change.reason)
            else:
                current.remove(change.reason)
                if not current:
                    endings[change.voice_id] = sequence

    return (reasons.keys() == voices.keys()
            and pedals == {'ordinary': positions.ordinary, 'selective': positions.selective}
            and all(reasons[voice.voice_id] == voice.reasons
                    and releases.get(voice.voice_id) == voice.released_sequence
                    and endings.get(voice.voice_id) == voice.ended_sequence for voice in facts.voices))


def collect_close_facts(db: sqlite3.Connection, rehearsal_id: int) -> CloseReadiness:
    pending = reconcile_pending_operations(db, rehearsal_id)
    positions = read_pedal_state(db, rehearsal_id)
    facts = CloseFacts(read_source_events(db, rehearsal_id), list_performance_voices(db, rehearsal_id))
    blockers = []
    if any(HoldReason.KEY in voice.reasons for voice in facts.voices):
        blockers.append('keys_down')
    if any(voice.reasons for voice in facts.voices):
        blockers.append('voices_sounding')
    if positions.ordinary or positions.selective:
        blockers.append('pedals_down')
    if pending:
        blockers.append('pending_operations')
    if not blockers and not _journal_agrees(facts, positions):
        blockers.append('source_facts_incomplete')
    return CloseReadiness(tuple(blockers), pending, None if blockers else facts)
