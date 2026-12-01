from dataclasses import dataclass
import json
import sqlite3

from session.storage import ServiceError


@dataclass(frozen=True)
class PedalRequest:
    rehearsal_id: int
    operation_id: str
    pedal: str
    action: str

    def payload(self) -> dict:
        return {'rehearsal_id': self.rehearsal_id, 'operation_id': self.operation_id,
                'pedal': self.pedal, 'action': self.action}


@dataclass(frozen=True)
class PedalReceipt:
    request: PedalRequest
    source_sequence: int
    locked_voice_ids: tuple[int, ...]

    def payload(self) -> dict:
        return {**self.request.payload(), 'status': 'accepted', 'source_sequence': self.source_sequence,
                'locked_voice_ids': list(self.locked_voice_ids)}


def create_receipt_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS pedal_requests (
            rehearsal_id INTEGER NOT NULL REFERENCES rehearsals(rehearsal_id),
            operation_id TEXT NOT NULL,
            pedal TEXT NOT NULL CHECK (pedal IN ('ordinary', 'selective')),
            action TEXT NOT NULL CHECK (action IN ('down', 'up')),
            receipt_json TEXT,
            PRIMARY KEY (rehearsal_id, operation_id)
        )
    ''')


def reserve_operation(db: sqlite3.Connection, request: PedalRequest) -> None:
    db.execute('''
        INSERT INTO pedal_requests (rehearsal_id, operation_id, pedal, action) VALUES (?, ?, ?, ?)
    ''', (request.rehearsal_id, request.operation_id, request.pedal, request.action))


def _request(row: sqlite3.Row) -> PedalRequest:
    return PedalRequest(row['rehearsal_id'], row['operation_id'], row['pedal'], row['action'])


def read_operation(
    db: sqlite3.Connection, rehearsal_id: int, operation_id: str
) -> tuple[PedalRequest, PedalReceipt | None] | None:
    row = db.execute('SELECT * FROM pedal_requests WHERE rehearsal_id = ? AND operation_id = ?',
                     (rehearsal_id, operation_id)).fetchone()
    if row is None:
        return None
    request = _request(row)
    if row['receipt_json'] is None:
        return request, None
    payload = json.loads(row['receipt_json'])
    return request, PedalReceipt(request, payload['source_sequence'], tuple(payload['locked_voice_ids']))


def fix_receipt(db: sqlite3.Connection, receipt: PedalReceipt) -> PedalReceipt:
    request = receipt.request
    stored = read_operation(db, request.rehearsal_id, request.operation_id)
    if stored is None or stored[0] != request:
        raise ServiceError(409, 'operation_conflict', 'Receipt does not match the reserved operation')
    if stored[1] is not None:
        if stored[1] != receipt:
            raise ServiceError(409, 'operation_conflict', 'Receipt differs from the original result')
        return stored[1]
    db.execute('''
        UPDATE pedal_requests SET receipt_json = ?
        WHERE rehearsal_id = ? AND operation_id = ? AND receipt_json IS NULL
    ''', (json.dumps(receipt.payload()), request.rehearsal_id, request.operation_id))
    return receipt


def list_pending_operations(db: sqlite3.Connection, rehearsal_id: int) -> tuple[PedalRequest, ...]:
    rows = db.execute('''
        SELECT * FROM pedal_requests WHERE rehearsal_id = ? AND receipt_json IS NULL
        ORDER BY operation_id
    ''', (rehearsal_id,))
    return tuple(_request(row) for row in rows)
