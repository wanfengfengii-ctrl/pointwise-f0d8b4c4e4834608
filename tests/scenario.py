from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import unittest
from urllib.parse import quote, urlencode

from console.delivery import DeliveryOutcome, PedalDelivery
from session.http import build_http_service


def classroom_score():
    return {
        'parts': [{'name': 'low', 'min_pitch': 40, 'max_pitch': 55},
                  {'name': 'high', 'min_pitch': 56, 'max_pitch': 72}],
        'notes': [{'part': 'high', 'beat': 4, 'pitch': 60},
                  {'part': 'low', 'beat': 4, 'pitch': 48}],
    }


def classroom_assignments():
    return [{'student': 'Lin', 'part': 'low'}, {'student': 'Yu', 'part': 'high'}]


class Client:
    def __init__(self, port):
        self.port = port

    def call(self, method, path, body=None, *, status=200):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            content = None if body is None else json.dumps(body).encode('utf-8')
            headers = {} if content is None else {'Content-Type': 'application/json'}
            connection.request(method, path, body=content, headers=headers)
            response = connection.getresponse()
            received = json.loads(response.read())
            if response.status != status:
                raise AssertionError(f'{method} {path}: expected {status}, got {response.status} {received}')
            return received
        finally:
            connection.close()

    def publish(self, score=None, *, status=201):
        return self.call('POST', '/scores', classroom_score() if score is None else score, status=status)

    def open(self, score_version, assignments=None, *, status=201):
        if assignments is None:
            assignments = classroom_assignments()
        return self.call('POST', '/rehearsals', {'score_version': score_version, 'assignments': assignments},
                         status=status)

    def start(self, score=None):
        return self.open(self.publish(score)['score_version'])['rehearsal_id']

    def key(self, rehearsal_id, action, part, pitch, beat, *, voice_id=None, status=200):
        data = {'action': action, 'part': part, 'pitch': pitch, 'beat': beat}
        if voice_id is not None:
            data['voice_id'] = voice_id
        return self.call('POST', f'/rehearsals/{rehearsal_id}/keys', data, status=status)

    def pedal(self, rehearsal_id, operation_id, pedal, action, *, status=200):
        return self.call('POST', f'/rehearsals/{rehearsal_id}/operations',
                         {'operation_id': operation_id, 'pedal': pedal, 'action': action}, status=status)

    def operation(self, rehearsal_id, operation_id, *, status=200):
        return self.call('GET', f'/rehearsals/{rehearsal_id}/operations/{quote(operation_id, safe="")}',
                         status=status)

    def voices(self, rehearsal_id, part=None, *, status=200):
        query = '' if part is None else '?' + urlencode({'part': part})
        reply = self.call('GET', f'/rehearsals/{rehearsal_id}/voices{query}', status=status)
        return reply['voices'] if status == 200 else reply

    def close(self, rehearsal_id, *, status=200):
        return self.call('POST', f'/rehearsals/{rehearsal_id}/close', {}, status=status)

    def review(self, rehearsal_id, *, status=200):
        return self.call('GET', f'/rehearsals/{rehearsal_id}/review', status=status)


@contextmanager
def running_service(database, *, delivery=None):
    with build_http_service(database, delivery=delivery) as service:
        serving = Thread(target=service.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        serving.start()
        try:
            yield Client(service.server_port)
        finally:
            service.shutdown()
            serving.join(timeout=5)
            if serving.is_alive():
                raise RuntimeError('HTTP listener did not shut down')


class ReplyGate:
    def __init__(self):
        self.committed = Event()
        self.finish = Event()


class InterruptedDelivery(PedalDelivery):
    """Interrupt one call at a selected boundary of the real local delivery."""

    def __init__(self, database):
        super().__init__(database)
        self._interruptions = {}
        self._lock = Lock()

    def before(self, rehearsal_id, operation_id):
        with self._lock:
            self._interruptions[rehearsal_id, operation_id] = ('before', None)

    def after(self, rehearsal_id, operation_id, gate=None):
        with self._lock:
            self._interruptions[rehearsal_id, operation_id] = ('after', gate)

    def send(self, request):
        with self._lock:
            boundary, gate = self._interruptions.pop((request.rehearsal_id, request.operation_id), (None, None))
        if boundary == 'before':
            return DeliveryOutcome('unknown')
        outcome = super().send(request)
        if boundary == 'after':
            if gate is not None:
                gate.committed.set()
                if not gate.finish.wait(8):
                    raise TimeoutError('test did not release the reply gate')
            return DeliveryOutcome('unknown')
        return outcome


def voice_ids(voices):
    return [voice['voice_id'] for voice in voices]


def play_review_example(client, rehearsal_id):
    client.pedal(rehearsal_id, 'O-down', 'ordinary', 'down')
    first = client.key(rehearsal_id, 'down', 'high', 60, 4)['voice_id']
    client.key(rehearsal_id, 'up', 'high', 60, 4, voice_id=first)
    second = client.key(rehearsal_id, 'down', 'high', 60, 4)['voice_id']
    client.pedal(rehearsal_id, 'S-down', 'selective', 'down')
    client.key(rehearsal_id, 'up', 'high', 60, 4, voice_id=second)
    client.pedal(rehearsal_id, 'O-up', 'ordinary', 'up')
    client.pedal(rehearsal_id, 'S-up', 'selective', 'up')
    return first, second


class RehearsalCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory(prefix='rehearsal-test-'))
        self.database = Path(directory) / 'classroom.sqlite3'

    def service(self, *, delivery=None):
        return running_service(self.database, delivery=delivery)
