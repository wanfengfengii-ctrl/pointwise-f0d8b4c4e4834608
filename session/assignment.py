from dataclasses import dataclass

from score.parts import ScorePart, validate_name


@dataclass(frozen=True)
class PartAssignment:
    student: str
    part: str


def validate_assignments(
    raw_assignments: object, parts: tuple[ScorePart, ...]
) -> tuple[PartAssignment, ...]:
    if not isinstance(raw_assignments, list):
        raise ValueError('assignments must be an array')
    part_names = {part.name for part in parts}
    students = set()
    assignments = []
    for raw in raw_assignments:
        if not isinstance(raw, dict) or raw.keys() != {'student', 'part'}:
            raise ValueError('each assignment needs student and part')
        student = validate_name(raw['student'], 'student')
        part = validate_name(raw['part'], 'assigned part')
        if student in students:
            raise ValueError(f'duplicate student {student}')
        if part not in part_names:
            raise ValueError(f'assigned part {part} is absent from the chosen score')
        students.add(student)
        assignments.append(PartAssignment(student, part))
    return tuple(assignments)
