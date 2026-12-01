from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from console.receipts import PedalRequest
from session.storage import open_database
from sound.pedals import PedalAcceptance, accept_pedal_operation, find_pedal_acceptance


@dataclass(frozen=True)
class DeliveryOutcome:
    status: Literal['accepted', 'not_accepted', 'unknown']
    acceptance: PedalAcceptance | None = None


class PedalDelivery:
    def __init__(self, database: str | Path):
        self.database = database

    def send(self, request: PedalRequest) -> DeliveryOutcome:
        with closing(open_database(self.database)) as db:
            accepted = accept_pedal_operation(db, request.rehearsal_id, request.operation_id,
                                              request.pedal, request.action)
        return DeliveryOutcome('accepted', accepted)

    def lookup(self, request: PedalRequest) -> DeliveryOutcome:
        with closing(open_database(self.database)) as db:
            accepted = find_pedal_acceptance(db, request.rehearsal_id, request.operation_id)
        if accepted is None:
            return DeliveryOutcome('not_accepted')
        return DeliveryOutcome('accepted', accepted)


def build_local_delivery(database: str | Path) -> PedalDelivery:
    return PedalDelivery(database)
