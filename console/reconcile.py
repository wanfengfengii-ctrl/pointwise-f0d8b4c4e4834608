import sqlite3

from console.delivery import DeliveryOutcome, PedalDelivery
from console.receipts import PedalReceipt, PedalRequest, fix_receipt, list_pending_operations, read_operation
from score.parts import validate_name
from session.lifecycle import get_session
from session.storage import ServiceError, write_transaction
from sound.pedals import PedalAcceptance, find_pedal_acceptance


def record_acceptance(
    db: sqlite3.Connection, request: PedalRequest, accepted: PedalAcceptance
) -> PedalReceipt:
    identity = PedalRequest(accepted.rehearsal_id, accepted.operation_id, accepted.pedal, accepted.action)
    if identity != request:
        raise ServiceError(409, 'operation_conflict', 'Source acceptance differs from the reserved operation')
    return fix_receipt(db, PedalReceipt(request, accepted.source_sequence, accepted.locked_voice_ids))


def operation_result(db: sqlite3.Connection, request: PedalRequest, outcome: DeliveryOutcome) -> dict:
    if outcome.status == 'accepted':
        if outcome.acceptance is None:
            raise RuntimeError('accepted delivery must include the source result')
        with write_transaction(db):
            return record_acceptance(db, request, outcome.acceptance).payload()
    stored = read_operation(db, request.rehearsal_id, request.operation_id)
    if stored is not None and stored[1] is not None:
        return stored[1].payload()
    return {**request.payload(), 'status': 'pending'}


def get_operation(
    db: sqlite3.Connection, delivery: PedalDelivery, rehearsal_id: int, operation_id: str
) -> dict:
    get_session(db, rehearsal_id)
    operation_id = validate_name(operation_id, 'operation_id')
    stored = read_operation(db, rehearsal_id, operation_id)
    if stored is None:
        raise ServiceError(404, 'operation_not_found', 'Operation does not exist')
    request, receipt = stored
    if receipt is not None:
        return receipt.payload()
    return operation_result(db, request, delivery.lookup(request))


def reconcile_pending_operations(db: sqlite3.Connection, rehearsal_id: int) -> tuple[str, ...]:
    pending = []
    for request in list_pending_operations(db, rehearsal_id):
        accepted = find_pedal_acceptance(db, rehearsal_id, request.operation_id)
        if accepted is None:
            pending.append(request.operation_id)
        else:
            record_acceptance(db, request, accepted)
    return tuple(pending)
