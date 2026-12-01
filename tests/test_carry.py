from tests.scenario import RehearsalCase, voice_ids


def open_one(client, part, beat, student, *, lo=55, hi=65, pitch=60):
    score = client.publish({
        'parts': [{'name': part, 'min_pitch': lo, 'max_pitch': hi}],
        'notes': [{'part': part, 'beat': beat, 'pitch': pitch}],
    })
    return client.open(score['score_version'], [{'student': student, 'part': part}])['rehearsal_id']


class CarryTests(RehearsalCase):
    def _pair(self, client):
        source = open_one(client, 'high', 4, 'Yu')
        target = open_one(client, 'low', 8, 'Lin')
        original = client.key(source, 'down', 'high', 60, 4)['voice_id']
        body = {'carry_id': 'lesson-note', 'voice_id': original,
                'target_rehearsal_id': target, 'target_part': 'low', 'target_beat': 8}
        return source, target, original, body

    def test_carry_transfers_hold_and_applies_target_ordinary_pedal(self):
        with self.service() as client:
            source, target, original, body = self._pair(client)
            client.pedal(target, 'O-down', 'ordinary', 'down')
            carried = client.call('POST', f'/rehearsals/{source}/carry', body)
            self.assertEqual(carried, {
                'carry_id': 'lesson-note', 'source_rehearsal_id': source,
                'source_voice_id': original, 'source_sequence': 2,
                'target_rehearsal_id': target, 'target_voice_id': 2,
                'target_sequence': 2,
            })
            self.assertEqual(client.voices(source), [])
            held, = client.voices(target)
            self.assertEqual((held['voice_id'], held['part'], held['pitch'], held['beat']),
                             (2, 'low', 60, 8))
            self.assertEqual(held['reasons'], ['key', 'ordinary'])

    def test_carry_rejects_invalid_and_unknown_references_without_advancing(self):
        with self.service() as client:
            source, target, original, body = self._pair(client)
            for changed in (
                {'carry_id': ''}, {'target_part': ''}, {'target_beat': 8.0},
                {'target_beat': True}, {'voice_id': '1'}, {'target_rehearsal_id': 2.0},
                {'extra': 1},
            ):
                with self.subTest(changed=changed):
                    self.assertEqual(
                        client.call('POST', f'/rehearsals/{source}/carry',
                                    {**body, **changed}, status=400)['error'],
                        'invalid_input')
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**body, 'target_rehearsal_id': 999}, status=404)['error'],
                'rehearsal_not_found')
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**body, 'voice_id': 999}, status=404)['error'],
                'voice_not_found')
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**body, 'target_rehearsal_id': source, 'target_part': 'high'},
                            status=409)['error'],
                'carry_same_rehearsal')
            # Rejected carry leaves the source voice held and does not spend a sequence.
            still_held, = client.voices(source)
            self.assertEqual(still_held['voice_id'], original)
            ok = client.call('POST', f'/rehearsals/{source}/carry', body)
            self.assertEqual(ok['source_sequence'], 2)

    def test_carry_rejects_unassigned_and_out_of_range_parts(self):
        with self.service() as client:
            source_score = client.publish({
                'parts': [{'name': 'high', 'min_pitch': 60, 'max_pitch': 72}],
                'notes': [{'part': 'high', 'beat': 4, 'pitch': 60}],
            })
            target_score = client.publish({
                'parts': [{'name': 'low', 'min_pitch': 40, 'max_pitch': 55},
                          {'name': 'mid', 'min_pitch': 55, 'max_pitch': 65}],
                'notes': [{'part': 'low', 'beat': 8, 'pitch': 48}],
            })
            source = client.open(source_score['score_version'],
                                 [{'student': 'Yu', 'part': 'high'}])['rehearsal_id']
            target = client.open(target_score['score_version'],
                                 [{'student': 'Lin', 'part': 'low'}])['rehearsal_id']
            original = client.key(source, 'down', 'high', 60, 4)['voice_id']
            base = {'carry_id': 'c', 'voice_id': original,
                    'target_rehearsal_id': target, 'target_beat': 8}
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**base, 'target_part': 'nope'}, status=404)['error'],
                'part_not_found')
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**base, 'target_part': 'mid'}, status=409)['error'],
                'part_not_assigned')
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**base, 'target_part': 'low'}, status=409)['error'],
                'pitch_out_of_range')
            self.assertEqual(voice_ids(client.voices(source)), [original])

    def test_carry_idempotent_replay_conflicts_on_changed_parameters(self):
        with self.service() as client:
            source, target, original, body = self._pair(client)
            carried = client.call('POST', f'/rehearsals/{source}/carry', body)
            self.assertEqual(client.call('POST', f'/rehearsals/{source}/carry', body), carried)
            conflict = client.call('POST', f'/rehearsals/{source}/carry',
                                   {**body, 'target_beat': 9}, status=409)
            self.assertEqual(conflict['error'], 'operation_conflict')
            # A second, different carry of the same voice is refused.
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**body, 'carry_id': 'other'}, status=409)['error'],
                'voice_not_active')

    def test_selective_pedal_does_not_capture_until_repressed(self):
        with self.service() as client:
            source, target, original, body = self._pair(client)
            client.pedal(target, 'S-down', 'selective', 'down')
            carried = client.call('POST', f'/rehearsals/{source}/carry', body)
            held, = client.voices(target)
            self.assertEqual(held['reasons'], ['key'])
            client.pedal(target, 'S-up', 'selective', 'up')
            redown = client.pedal(target, 'S-down-2', 'selective', 'down')
            self.assertEqual(redown['locked_voice_ids'], [carried['target_voice_id']])
            self.assertEqual(client.voices(target)[0]['reasons'],
                             ['key', 'selective'])

    def test_continuation_cannot_be_released_locally_or_carried_again(self):
        with self.service() as client:
            source, target, original, body = self._pair(client)
            carried = client.call('POST', f'/rehearsals/{source}/carry', body)
            local = carried['target_voice_id']
            refused = client.key(target, 'up', 'low', 60, 8, voice_id=local, status=409)
            self.assertEqual(refused['error'], 'invalid_key_release')
            again = client.call('POST', f'/rehearsals/{target}/carry', {
                'carry_id': 'nested', 'voice_id': local,
                'target_rehearsal_id': source, 'target_part': 'high', 'target_beat': 4,
            }, status=409)
            self.assertEqual(again['error'], 'voice_is_continuation')

    def test_forwarded_release_works_after_source_close_and_only_once(self):
        with self.service() as client:
            source, target, original, body = self._pair(client)
            client.pedal(target, 'O-down', 'ordinary', 'down')
            carried = client.call('POST', f'/rehearsals/{source}/carry', body)
            source_review = client.close(source)
            onset, = source_review['performances']
            self.assertEqual(onset['released_sequence'], None)
            self.assertEqual(onset['ended_sequence'], carried['source_sequence'])
            self.assertEqual(onset['end_cause'],
                             {'kind': 'carry_out', 'sequence': carried['source_sequence'],
                              'carry_id': 'lesson-note'})
            release = client.key(source, 'up', 'high', 60, 9, voice_id=original)
            self.assertEqual((release['rehearsal_id'], release['voice_id'], release['sequence']),
                             (target, carried['target_voice_id'], 3))
            self.assertEqual(release['voices'][0]['reasons'], ['ordinary'])
            duplicate = client.key(source, 'up', 'high', 60, 9,
                                   voice_id=original, status=409)
            self.assertEqual(duplicate['error'], 'invalid_key_release')
            stop = client.pedal(target, 'O-up', 'ordinary', 'up')
            target_review = client.close(target)
            continuation, = target_review['continuations']
            self.assertEqual(continuation['carry'], carried)
            self.assertEqual(continuation['released_sequence'], release['sequence'])
            self.assertEqual(continuation['end_cause']['operation_id'], 'O-up')
            self.assertEqual(continuation['ended_sequence'], stop['source_sequence'])
            self.assertEqual(target_review['performances'], [])
            self.assertEqual(target_review['missing'], [
                {'part': 'low', 'beat': 8, 'pitch': 60, 'note_index': 0}])
            self.assertEqual(client.review(source), source_review)

    def test_reclaim_after_restart_returns_original_receipt(self):
        with self.service() as client:
            source, target, original, body = self._pair(client)
            carried = client.call('POST', f'/rehearsals/{source}/carry', body)
        with self.service() as client:
            self.assertEqual(client.call('POST', f'/rehearsals/{source}/carry', body), carried)
            self.assertEqual(
                client.call('POST', f'/rehearsals/{source}/carry',
                            {**body, 'target_beat': 1}, status=409)['error'],
                'operation_conflict')
