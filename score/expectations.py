from dataclasses import dataclass

from score.parts import ScorePart
from score.phrase import PhraseNote


@dataclass(frozen=True)
class ExpectedOnset:
    part: str
    beat: int
    pitch: int
    note_index: int


def build_expectations(
    parts: tuple[ScorePart, ...], notes: tuple[PhraseNote, ...]
) -> tuple[ExpectedOnset, ...]:
    order = {part.name: part.order for part in parts}
    ordered = sorted(notes, key=lambda note: (note.beat, order[note.part], note.note_index))
    return tuple(ExpectedOnset(note.part, note.beat, note.pitch, note.note_index) for note in ordered)
