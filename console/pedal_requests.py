import sqlite3

from console.delivery import PedalDelivery
from console.receipts import PedalRequest, read_operation, reserve_operation
from console.reconcile import operation_result
from score.parts import validate_name
from session.lifecycle import get_session, require_open_session
from session.storage import ServiceError, write_transaction


def pedal_operation(
    db: sqlite3.Connection, delivery: PedalDelivery, rehearsal_id: int,
    operation_id: str, pedal: str, action: str,
) -> dict:
    operation_id = validate_name(operation_id, 'operation_id')
    if pedal not in ('ordinary', 'selective') or action not in ('down', 'up'):
        raise ValueError('pedal must be ordinary/selective and action must be down/up')
    request = PedalRequest(rehearsal_id, operation_id, pedal, action)
    with write_transaction(db):
        get_session(db, rehearsal_id)
        stored = read_operation(db, rehearsal_id, operation_id)
        if stored is None:
            require_open_session(db, rehearsal_id)
            reserve_operation(db, request)
        else:
            original, receipt = stored
            if original != request:
                raise ServiceError(409, 'operation_conflict', 'Operation parameters differ')
            if receipt is not None:
                return receipt.payload()

    outcome = delivery.lookup(request)
    if outcome.status == 'not_accepted':
        outcome = delivery.send(request)
    return operation_result(db, request, outcome)
