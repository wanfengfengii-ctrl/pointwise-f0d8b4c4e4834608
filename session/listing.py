from dataclasses import asdict, dataclass
import sqlite3

from score.parts import ScorePart, find_part, validate_name
from score.revisions import ScoreVersion, get_score_version
from session.lifecycle import Rehearsal, get_session
from session.storage import ServiceError


@dataclass(frozen=True)
class SessionContext:
    rehearsal: Rehearsal
    score: ScoreVersion

    def payload(self) -> dict:
        return {
            'rehearsal_id': self.rehearsal.rehearsal_id,
            'status': self.rehearsal.status,
            'assignments': [asdict(item) for item in self.rehearsal.assignments],
            **self.score.payload(),
        }


def read_session_context(db: sqlite3.Connection, rehearsal_id: int) -> SessionContext:
    rehearsal = get_session(db, rehearsal_id)
    return SessionContext(rehearsal, get_score_version(db, rehearsal.score_version))


def resolve_session_part(context: SessionContext, name: str) -> ScorePart:
    part = find_part(context.score.parts, validate_name(name, 'part'))
    if part is None:
        raise ServiceError(404, 'part_not_found', 'Part does not exist in the rehearsed score')
    return part
