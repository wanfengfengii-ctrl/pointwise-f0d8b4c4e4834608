from dataclasses import dataclass
from enum import StrEnum


class HoldReason(StrEnum):
    KEY = 'key'
    ORDINARY = 'ordinary'
    SELECTIVE = 'selective'


@dataclass(frozen=True)
class HoldChange:
    voice_id: int
    reason: HoldReason
    added: bool


def add_hold_reason(
    voice_id: int, reasons: frozenset[HoldReason], reason: HoldReason
) -> HoldChange | None:
    if reason not in reasons:
        return HoldChange(voice_id, reason, True)
    return None


def remove_hold_reason(
    voice_id: int, reasons: frozenset[HoldReason], reason: HoldReason
) -> HoldChange | None:
    if reason in reasons:
        return HoldChange(voice_id, reason, False)
    return None


def is_sounding(reasons: frozenset[HoldReason]) -> bool:
    return bool(reasons)
