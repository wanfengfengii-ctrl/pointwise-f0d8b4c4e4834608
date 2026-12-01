import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from console.delivery import PedalDelivery, build_local_delivery
from console.pedal_requests import pedal_operation
from console.receipts import create_receipt_tables
from console.reconcile import get_operation
from review.archive import create_review_tables, get_review
from review.close import close_session
from score.revisions import create_score_tables, get_score_version, put_score
from session.lifecycle import create_session_tables
from session.listing import read_session_context
from session.opening import open_session
from session.storage import ServiceError, initialize_database, open_database, valid_identifier
from sound.carry import CarryRequest, carry_note, create_carry_tables
from sound.journal import create_journal_tables
from sound.keys import KeyEvent, key_event
from sound.pedals import create_pedal_tables
from sound.voices import create_voice_tables, get_voices


_TABLES = (create_score_tables, create_session_tables, create_journal_tables, create_voice_tables,
           create_pedal_tables, create_receipt_tables, create_carry_tables, create_review_tables)
_MAX_BODY = 1024 * 1024


def _fields(body: dict, required: tuple[str, ...] = (), optional: tuple[str, ...] = ()) -> dict:
    if set(required) - body.keys() or body.keys() - set(required + optional):
        raise ValueError('missing or unexpected request fields')
    return body


def _path_id(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise ValueError('path identifier must be a positive integer')
    number = int(value)
    if not valid_identifier(number):
        raise ValueError('path identifier is out of range')
    return number


def _invalid_constant(value: str):
    raise ValueError(f'invalid JSON number {value}')


class RehearsalRequestHandler(BaseHTTPRequestHandler):
    database: Path
    delivery: PedalDelivery

    def do_GET(self):
        self._serve()

    def do_POST(self):
        self._serve()

    def log_message(self, format, *args):
        return

    def _serve(self):
        try:
            with closing(open_database(self.database)) as db:
                status, payload = self._dispatch(db)
        except ServiceError as exc:
            status = exc.status
            payload = {'error': exc.code, 'message': str(exc)}
            if exc.details:
                payload['details'] = exc.details
        except ValueError as exc:
            status = 400
            payload = {'error': 'invalid_input', 'message': str(exc)}
        self._send_json(status, payload)

    def _send_json(self, status: int, payload: dict) -> None:
        content = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _read_object(self) -> dict:
        length = self.headers.get('Content-Length', '')
        if not length.isascii() or not length.isdecimal() or len(length) > 10:
            raise ValueError('a valid Content-Length is required')
        size = int(length)
        if size > _MAX_BODY:
            raise ServiceError(413, 'body_too_large', 'JSON body exceeds 1 MiB')
        raw = self.rfile.read(size).decode('utf-8')
        body = json.loads(raw, parse_constant=_invalid_constant)
        if not isinstance(body, dict):
            raise ValueError('request body must be a JSON object')
        return body

    def _dispatch(self, db) -> tuple[int, dict]:
        target = urlsplit(self.path)
        path = target.path.split('/')[1:]
        query = parse_qs(target.query, keep_blank_values=True, strict_parsing=True)
        voices_query = (self.command == 'GET' and len(path) == 3
                        and path[0] == 'rehearsals' and path[2] == 'voices')
        if query and (not voices_query or set(query) != {'part'} or len(query['part']) != 1):
            raise ValueError('only one part query parameter is supported on live voice requests')
        if self.command == 'GET' and path == ['ready']:
            return 200, {'status': 'ready'}
        if self.command == 'POST' and path == ['scores']:
            data = _fields(self._read_object(), ('parts', 'notes'))
            return 201, put_score(db, **data).payload()
        if self.command == 'GET' and len(path) == 2 and path[0] == 'scores':
            return 200, get_score_version(db, _path_id(path[1])).payload()
        if self.command == 'POST' and path == ['rehearsals']:
            data = _fields(self._read_object(), ('score_version', 'assignments'))
            return 201, open_session(db, **data).payload()
        if len(path) >= 2 and path[0] == 'rehearsals':
            rehearsal_id = _path_id(path[1])
            if self.command == 'GET':
                return self._read_rehearsal(db, rehearsal_id, path[2:], query)
            return self._act_on_rehearsal(db, rehearsal_id, path[2:])
        raise ServiceError(404, 'route_not_found', 'HTTP route does not exist')

    def _read_rehearsal(self, db, rehearsal_id: int, tail: list[str], query: dict) -> tuple[int, dict]:
        if not tail:
            return 200, read_session_context(db, rehearsal_id).payload()
        if tail == ['voices']:
            part = query.get('part', [None])[0]
            voices = get_voices(db, rehearsal_id, part)
            return 200, {'rehearsal_id': rehearsal_id, 'voices': [voice.payload() for voice in voices]}
        if tail == ['review']:
            return 200, get_review(db, rehearsal_id).payload()
        if len(tail) == 2 and tail[0] == 'operations':
            result = get_operation(db, self.delivery, rehearsal_id, unquote(tail[1], errors='strict'))
            return (202 if result['status'] == 'pending' else 200), result
        raise ServiceError(404, 'route_not_found', 'HTTP route does not exist')

    def _act_on_rehearsal(self, db, rehearsal_id: int, tail: list[str]) -> tuple[int, dict]:
        if tail == ['keys']:
            data = _fields(self._read_object(), ('action', 'part', 'pitch', 'beat'), ('voice_id',))
            return 200, key_event(db, rehearsal_id, KeyEvent(**data)).payload()
        if tail == ['operations']:
            data = _fields(self._read_object(), ('operation_id', 'pedal', 'action'))
            result = pedal_operation(db, self.delivery, rehearsal_id, **data)
            return (202 if result['status'] == 'pending' else 200), result
        if tail == ['close']:
            _fields(self._read_object())
            return 200, close_session(db, rehearsal_id).payload()
        if tail == ['carry']:
            data = _fields(self._read_object(),
                           ('carry_id', 'voice_id', 'target_rehearsal_id', 'target_part', 'target_beat'))
            request = CarryRequest.parse(data)
            return 200, carry_note(db, rehearsal_id, request).payload()
        raise ServiceError(404, 'route_not_found', 'HTTP route does not exist')


def build_http_service(
    database: str | Path, port: int = 0, *, delivery: PedalDelivery | None = None
) -> ThreadingHTTPServer:
    path = Path(database)
    initialize_database(path, _TABLES)

    class Handler(RehearsalRequestHandler):
        pass

    Handler.database = path
    Handler.delivery = delivery if delivery is not None else build_local_delivery(path)
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the classroom rehearsal HTTP service')
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--host', default='127.0.0.1', choices=('127.0.0.1',))
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    with build_http_service(args.database, args.port) as server:
        print(f'Listening on http://{args.host}:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
