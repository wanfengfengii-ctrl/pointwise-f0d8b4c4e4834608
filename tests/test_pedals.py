from concurrent.futures import ThreadPoolExecutor
import json

from tests.scenario import InterruptedDelivery, RehearsalCase, ReplyGate, voice_ids


class PedalTests(RehearsalCase):
    def test_c5_selective_keeps_only_the_captured_voice(self):
        with self.service() as client:
            rehearsal = client.start()
            first = client.key(rehearsal, 'down', 'low', 48, 4)['voice_id']
            accepted = client.pedal(rehearsal, 'S1', 'selective', 'down')
            second = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
            client.key(rehearsal, 'up', 'low', 48, 4, voice_id=first)
            client.key(rehearsal, 'up', 'high', 60, 4, voice_id=second)
            self.assertEqual(accepted['locked_voice_ids'], [first])
            self.assertEqual(accepted['source_sequence'], 2)
            self.assertEqual(voice_ids(client.voices(rehearsal)), [first])
            self.assertEqual(client.operation(rehearsal, 'S1'), accepted)
            repeated_down = client.pedal(rehearsal, 'S-again', 'selective', 'down')
            self.assertEqual(repeated_down['locked_voice_ids'], [first])
            client.pedal(rehearsal, 'S2', 'selective', 'up')
            self.assertEqual(client.voices(rehearsal), [])

    def _same_pitch_rehearsal(self, *, release_before_restart):
        delivery = InterruptedDelivery(self.database)
        with self.service(delivery=delivery) as client:
            rehearsal = client.start()
            self.assertEqual(client.pedal(rehearsal, 'O1', 'ordinary', 'down')['source_sequence'], 1)
            a = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
            self.assertEqual(client.key(rehearsal, 'up', 'high', 60, 4, voice_id=a)['sequence'], 3)
            b = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
            self.assertEqual((a, b), (2, 4))
            gate = ReplyGate()
            delivery.after(rehearsal, 'S1', gate)
            with ThreadPoolExecutor(max_workers=1) as executor:
                pending_response = executor.submit(client.pedal, rehearsal, 'S1', 'selective', 'down', status=202)
                try:
                    self.assertTrue(gate.committed.wait(5), 'source acceptance did not reach the response boundary')
                    self.assertEqual(client.key(rehearsal, 'up', 'high', 60, 4, voice_id=b)['sequence'], 6)
                    c = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
                    self.assertEqual(c, 7)
                    self.assertEqual(client.key(rehearsal, 'up', 'high', 60, 4, voice_id=c)['sequence'], 8)
                    self.assertEqual(client.pedal(rehearsal, 'O2', 'ordinary', 'up')['source_sequence'], 9)
                    after_ordinary = voice_ids(client.voices(rehearsal))
                finally:
                    gate.finish.set()
                pending = pending_response.result(timeout=5)
            self.assertEqual(pending['status'], 'pending')
            self.assertNotIn('source_sequence', pending)
            self.assertNotIn('locked_voice_ids', pending)
            self.assertEqual(after_ordinary, [b])
            if release_before_restart:
                self.assertEqual(client.pedal(rehearsal, 'S2', 'selective', 'up')['source_sequence'], 10)
                self.assertEqual(client.voices(rehearsal), [])

        with self.service() as client:
            replay = client.pedal(rehearsal, 'S1', 'selective', 'down')
            self.assertEqual(replay['status'], 'accepted')
            self.assertEqual(replay['source_sequence'], 5)
            self.assertEqual(replay['locked_voice_ids'], [b])
            self.assertEqual(client.operation(rehearsal, 'S1'), replay)
            if not release_before_restart:
                self.assertEqual(voice_ids(client.voices(rehearsal)), [b])
                self.assertEqual(client.pedal(rehearsal, 'S2', 'selective', 'up')['source_sequence'], 10)
            self.assertEqual(client.voices(rehearsal), [])
            frozen = client.close(rehearsal)
            self.assertEqual(frozen['source_event_count'], 10)
            self.assertEqual(client.review(rehearsal), frozen)
            self.assertEqual(client.operation(rehearsal, 'S1'), replay)
        return after_ordinary, replay, frozen

    def test_c6_reopen_and_reclaim_while_captured_voice_sounds(self):
        sounding, receipt, review = self._same_pitch_rehearsal(release_before_restart=False)
        actual = {'sounding': sounding}
        downstream = {'source_sequence': receipt['source_sequence'], 'locked_voice_ids': receipt['locked_voice_ids'],
                      'source_event_count': review['source_event_count']}
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'c6', 'input': {'pitch': 60, 'press_sequences': [2, 4, 7], 'selective_down': 5,
                                      'ordinary_up': 9, 'selective_up': 10, 'reply_discarded': True},
            'expected': {'sounding': [4]}, 'actual': actual,
            'downstream_expected': {'source_sequence': 5, 'locked_voice_ids': [4], 'source_event_count': 10},
            'downstream_actual': downstream,
            'code_paths': ['sound/keys.py', 'sound/pedals.py', 'console/reconcile.py', 'review/close.py'],
            'oracle': 'At event 5, voice 2 has released and voice 7 has not started. Only voice 4 can persist after event 9. Reclaim adds no source event.',
        }, ensure_ascii=False, sort_keys=True), flush=True)

    def test_c6_release_before_reclaim(self):
        self._same_pitch_rehearsal(release_before_restart=True)

    def test_c6_before_acceptance_uses_keys_at_actual_delivery(self):
        delivery = InterruptedDelivery(self.database)
        with self.service(delivery=delivery) as client:
            rehearsal = client.start()
            client.pedal(rehearsal, 'O1', 'ordinary', 'down')
            b = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
            delivery.before(rehearsal, 'S1')
            pending = client.pedal(rehearsal, 'S1', 'selective', 'down', status=202)
            self.assertEqual(pending['status'], 'pending')
            self.assertNotIn('locked_voice_ids', pending)
            release = client.key(rehearsal, 'up', 'high', 60, 4, voice_id=b)
            self.assertEqual(release['sequence'], 3)
            self.assertEqual(voice_ids(release['voices']), [b])
            self.assertEqual(client.operation(rehearsal, 'S1', status=202), pending)
            c = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
            accepted = client.pedal(rehearsal, 'S1', 'selective', 'down')
            self.assertEqual(c, 4)
            self.assertEqual(accepted['source_sequence'], 5)
            self.assertEqual(accepted['locked_voice_ids'], [c])
            client.key(rehearsal, 'up', 'high', 60, 4, voice_id=c)
            client.pedal(rehearsal, 'O2', 'ordinary', 'up')
            self.assertEqual(voice_ids(client.voices(rehearsal)), [c])
            client.pedal(rehearsal, 'S2', 'selective', 'up')
            self.assertEqual(client.voices(rehearsal), [])

    def test_c6_releasing_either_reason_leaves_the_other(self):
        with self.service() as client:
            for first, last in (('ordinary', 'selective'), ('selective', 'ordinary')):
                with self.subTest(first=first):
                    rehearsal = client.start()
                    client.pedal(rehearsal, 'O-down', 'ordinary', 'down')
                    press = client.key(rehearsal, 'down', 'high', 60, 4)
                    voice_id = press['voice_id']
                    self.assertEqual(client.pedal(rehearsal, 'S-down', 'selective', 'down')['locked_voice_ids'], [voice_id])
                    release = client.key(rehearsal, 'up', 'high', 60, 4, voice_id=voice_id)
                    self.assertEqual(release['voices'][0]['reasons'], ['ordinary', 'selective'])
                    client.pedal(rehearsal, 'first-up', first, 'up')
                    remaining, = client.voices(rehearsal)
                    self.assertEqual(remaining['voice_id'], voice_id)
                    self.assertEqual(remaining['reasons'], [last])
                    final = client.pedal(rehearsal, 'last-up', last, 'up')
                    self.assertEqual(client.voices(rehearsal), [])
                    self.assertEqual(client.close(rehearsal)['performances'][0]['ended_sequence'], final['source_sequence'])

    def test_c6_parameter_conflict_preserves_pending_and_accepted_operations(self):
        delivery = InterruptedDelivery(self.database)
        with self.service(delivery=delivery) as client:
            rehearsal = client.start()
            self.assertEqual(client.operation(rehearsal, 'missing', status=404)['error'], 'operation_not_found')
            voice_id = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
            operation = 'pedal / 1'
            delivery.before(rehearsal, operation)
            pending = client.pedal(rehearsal, operation, 'selective', 'down', status=202)
            self.assertEqual(client.pedal(rehearsal, operation, 'selective', 'up', status=409)['error'], 'operation_conflict')
            self.assertEqual(client.operation(rehearsal, operation, status=202), pending)
            accepted = client.pedal(rehearsal, operation, 'selective', 'down')
            self.assertEqual(accepted['source_sequence'], 2)
            self.assertEqual(accepted['locked_voice_ids'], [voice_id])
            for pedal, action in (('selective', 'up'), ('ordinary', 'down')):
                self.assertEqual(client.pedal(rehearsal, operation, pedal, action, status=409)['error'], 'operation_conflict')
            self.assertEqual(client.operation(rehearsal, operation), accepted)
            release = client.key(rehearsal, 'up', 'high', 60, 4, voice_id=voice_id)
            self.assertEqual(release['sequence'], 3)
            self.assertEqual(voice_ids(release['voices']), [voice_id])
