from dataclasses import dataclass


@dataclass(frozen=True)
class ScorePart:
    name: str
    min_pitch: int
    max_pitch: int
    order: int

    def contains(self, pitch: int) -> bool:
        return self.min_pitch <= pitch <= self.max_pitch


def validate_name(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be a nonempty string')
    value.encode('utf-8')
    return value


def validate_parts(raw_parts: object) -> tuple[ScorePart, ...]:
    if not isinstance(raw_parts, list) or not raw_parts:
        raise ValueError('parts must be a nonempty array')
    parts = []
    names = set()
    for order, raw in enumerate(raw_parts):
        if not isinstance(raw, dict) or raw.keys() != {'name', 'min_pitch', 'max_pitch'}:
            raise ValueError('each part needs name, min_pitch and max_pitch')
        name = validate_name(raw['name'], 'part name')
        low, high = raw['min_pitch'], raw['max_pitch']
        if type(low) is not int or type(high) is not int or low > high:
            raise ValueError(f'invalid pitch range for part {name}')
        if name in names:
            raise ValueError(f'duplicate part {name}')
        names.add(name)
        parts.append(ScorePart(name, low, high, order))
    return tuple(parts)


def find_part(parts: tuple[ScorePart, ...], name: str) -> ScorePart | None:
    return next((part for part in parts if part.name == name), None)
