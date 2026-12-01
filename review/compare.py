from collections import defaultdict, deque
from dataclasses import dataclass

from review.performances import PerformedOnset
from score.expectations import ExpectedOnset


@dataclass(frozen=True)
class ScoreComparison:
    matched: tuple[tuple[int, int], ...]
    missing: tuple[ExpectedOnset, ...]
    extra: tuple[PerformedOnset, ...]


def compare_onsets(
    expected: tuple[ExpectedOnset, ...], performed: tuple[PerformedOnset, ...]
) -> ScoreComparison:
    remaining = defaultdict(deque)
    for onset in expected:
        remaining[onset.beat, onset.part, onset.pitch].append(onset)

    matched = []
    extra = []
    consumed = set()
    for onset in performed:
        candidates = remaining.get((onset.beat, onset.part, onset.pitch))
        if candidates:
            chosen = candidates.popleft()
            consumed.add(chosen.note_index)
            matched.append((chosen.note_index, onset.voice_id))
        else:
            extra.append(onset)
    missing = tuple(onset for onset in expected if onset.note_index not in consumed)
    return ScoreComparison(tuple(matched), missing, tuple(extra))
