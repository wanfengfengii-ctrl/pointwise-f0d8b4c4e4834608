from collections import defaultdict
from dataclasses import dataclass, replace

from review.reconcile import CloseFacts
from score.parts import ScorePart
from sound.carry import list_incoming_carries
from sound.holds import HoldReason
from sound.journal import SourceEvent
from sound.voices import VOICE_CONTINUATION


@dataclass(frozen=True)
class HoldProvenance:
    reason: str
    pedal_operation_id: str
    pedal_sequence: int
    added_sequence: int
    removed_sequence: int | None = None
    release_operation_id: str | None = None


@dataclass(frozen=True)
class PerformedOnset:
    voice_id: int
    part: str
    pitch: int
    beat: int
    started_sequence: int
    released_sequence: int | None
    ended_sequence: int | None
    end_cause: dict | None
    hold_provenance: tuple[HoldProvenance, ...]


def _end_cause(event: SourceEvent) -> dict:
    cause = {'kind': event.kind, 'sequence': event.sequence}
    if event.operation_id is not None:
        cause['operation_id'] = event.operation_id
    if 'carry_id' in event.data:
        cause['carry_id'] = event.data['carry_id']
    return cause


def _collect_provenance(events: tuple[SourceEvent, ...]) -> dict[int, list[HoldProvenance]]:
    by_voice: dict[int, list[HoldProvenance]] = defaultdict(list)
    open_spans: dict[tuple[int, HoldReason], HoldProvenance] = {}
    cycles: dict[str, SourceEvent] = {}
    for event in events:
        pedal = event.data['pedal'] if event.kind == 'pedal' else None
        if pedal is not None and event.data['action'] == 'down':
            cycles.setdefault(pedal, event)
        for change in event.changes:
            if change.reason is HoldReason.KEY:
                continue
            key = (change.voice_id, change.reason)
            if change.added:
                origin = cycles[change.reason]
                open_spans[key] = HoldProvenance(change.reason, origin.operation_id,
                                                 origin.sequence, event.sequence)
            else:
                span = open_spans.pop(key)
                by_voice[change.voice_id].append(replace(span, removed_sequence=event.sequence,
                                                        release_operation_id=event.operation_id))
        if pedal is not None and event.data['action'] == 'up':
            cycles.pop(pedal, None)
    for (voice_id, _), span in open_spans.items():
        by_voice[voice_id].append(span)
    return by_voice


def _onset_voices(facts: CloseFacts):
    return tuple(voice for voice in facts.voices if voice.kind != VOICE_CONTINUATION)


def build_performances(facts: CloseFacts, parts: tuple[ScorePart, ...]) -> tuple[PerformedOnset, ...]:
    by_sequence = {event.sequence: event for event in facts.events}
    by_voice = _collect_provenance(facts.events)
    order = {part.name: part.order for part in parts}
    performances = []
    for voice in sorted(_onset_voices(facts),
                        key=lambda row: (row.beat, order[row.part], row.started_sequence)):
        end = by_sequence.get(voice.ended_sequence)
        cause = _end_cause(end) if end is not None else None
        holds = tuple(sorted(by_voice.get(voice.voice_id, []),
                             key=lambda item: (item.added_sequence, item.reason)))
        performances.append(PerformedOnset(
            voice.voice_id, voice.part, voice.pitch, voice.beat, voice.started_sequence,
            voice.released_sequence, voice.ended_sequence, cause, holds,
        ))
    return tuple(performances)


def build_continuations(
    db, facts: CloseFacts, parts: tuple[ScorePart, ...], rehearsal_id: int
) -> tuple[dict, ...]:
    by_sequence = {event.sequence: event for event in facts.events}
    by_voice = _collect_provenance(facts.events)
    order = {part.name: part.order for part in parts}
    receipts = {
        receipt.target_voice_id: receipt
        for receipt in list_incoming_carries(db, rehearsal_id)
    }
    continuation_voices = sorted(
        (voice for voice in facts.voices if voice.kind == VOICE_CONTINUATION),
        key=lambda row: (row.beat, order[row.part], row.started_sequence),
    )
    entries = []
    for voice in continuation_voices:
        end = by_sequence.get(voice.ended_sequence)
        cause = _end_cause(end) if end is not None else None
        holds = tuple(sorted(by_voice.get(voice.voice_id, []),
                             key=lambda item: (item.added_sequence, item.reason)))
        entry = {
            'voice_id': voice.voice_id,
            'part': voice.part,
            'pitch': voice.pitch,
            'beat': voice.beat,
            'started_sequence': voice.started_sequence,
            'released_sequence': voice.released_sequence,
            'ended_sequence': voice.ended_sequence,
            'end_cause': cause,
            'hold_provenance': [hold.__dict__ for hold in holds],
        }
        receipt = receipts.get(voice.voice_id)
        if receipt is not None:
            entry['carry'] = receipt.payload()
        entries.append(entry)
    return tuple(entries)
