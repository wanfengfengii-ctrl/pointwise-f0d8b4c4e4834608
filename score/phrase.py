from dataclasses import dataclass

from score.parts import ScorePart, validate_name


@dataclass(frozen=True)
class PhraseNote:
    part: str
    beat: int
    pitch: int
    note_index: int


def validate_phrase(raw_notes: object, parts: tuple[ScorePart, ...]) -> tuple[PhraseNote, ...]:
    if not isinstance(raw_notes, list):
        raise ValueError('notes must be an array')
    by_name = {part.name: part for part in parts}
    notes = []
    for index, raw in enumerate(raw_notes):
        if not isinstance(raw, dict) or raw.keys() != {'part', 'beat', 'pitch'}:
            raise ValueError('each note needs part, beat and pitch')
        name = validate_name(raw['part'], 'note part')
        if name not in by_name:
            raise ValueError(f'unknown note part at note {index}')
        beat, pitch = raw['beat'], raw['pitch']
        if type(beat) is not int:
            raise ValueError(f'beat must be an integer at note {index}')
        if type(pitch) is not int or not by_name[name].contains(pitch):
            raise ValueError(f'pitch outside {name} range at note {index}')
        notes.append(PhraseNote(name, beat, pitch, index))
    return tuple(notes)
