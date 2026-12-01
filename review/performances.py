from collections import defaultdict
from dataclasses import dataclass, replace

from review.reconcile import CloseFacts
from score.parts import ScorePart
from sound.holds import HoldReason
from sound.journal import SourceEvent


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


def build_performances(facts: CloseFacts, parts: tuple[ScorePart, ...]) -> tuple[PerformedOnset, ...]:
    by_sequence = {event.sequence: event for event in facts.events}
    by_voice = _collect_provenance(facts.events)
    order = {part.name: part.order for part in parts}
    performances = []
    for voice in sorted(facts.voices, key=lambda row: (row.beat, order[row.part], row.started_sequence)):
        end = by_sequence.get(voice.ended_sequence)
        cause = None
        if end is not None:
            cause = {'kind': end.kind, 'sequence': end.sequence, 'operation_id': end.operation_id}
        holds = tuple(sorted(by_voice.get(voice.voice_id, []),
                             key=lambda item: (item.added_sequence, item.reason)))
        performances.append(PerformedOnset(
            voice.voice_id, voice.part, voice.pitch, voice.beat, voice.started_sequence,
            voice.released_sequence, voice.ended_sequence, cause, holds,
        ))
    return tuple(performances)
