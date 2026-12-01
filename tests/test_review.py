from tests.scenario import InterruptedDelivery, RehearsalCase, classroom_score, play_review_example


class ReviewTests(RehearsalCase):
    def test_c7_missing_low_and_extra_high(self):
        with self.service() as client:
            rehearsal = client.start()
            first, second = play_review_example(client, rehearsal)
            self.assertEqual((first, second), (2, 4))
            report = client.close(rehearsal)
            self.assertEqual(report['missing'], [{'part': 'low', 'beat': 4, 'pitch': 48, 'note_index': 1}])
            self.assertEqual(report['matched'], [{'note_index': 0, 'voice_id': first}])
            self.assertEqual([extra['voice_id'] for extra in report['extra']], [second])
            self.assertEqual([item['voice_id'] for item in report['performances']], [first, second])
            self.assertEqual(report['extra'][0], report['performances'][1])
            self.assertEqual([item['ended_sequence'] for item in report['performances']], [7, 8])
            self.assertEqual(client.review(rehearsal), report)
        with self.service() as client:
            self.assertEqual(client.review(rehearsal), report)

    def test_c7_repeated_onsets_are_consumed_one_at_a_time(self):
        with self.service() as client:
            score = classroom_score()
            score['notes'].append({'part': 'high', 'beat': 4, 'pitch': 60})
            rehearsal = client.start(score)
            # An earlier source event can have a later musical beat.
            late = client.key(rehearsal, 'down', 'high', 60, 5)['voice_id']
            client.key(rehearsal, 'up', 'high', 60, 5, voice_id=late)
            highs = []
            for _ in range(3):
                voice_id = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
                client.key(rehearsal, 'up', 'high', 60, 4, voice_id=voice_id)
                highs.append(voice_id)
            report = client.close(rehearsal)
            self.assertEqual([item['voice_id'] for item in report['performances']], [*highs, late])
            self.assertEqual(report['matched'], [{'note_index': 0, 'voice_id': highs[0]},
                                                 {'note_index': 2, 'voice_id': highs[1]}])
            self.assertEqual(report['missing'], [{'part': 'low', 'beat': 4, 'pitch': 48, 'note_index': 1}])
            self.assertEqual([item['voice_id'] for item in report['extra']], [highs[2], late])

    def test_c7_silent_and_empty_rehearsals(self):
        with self.service() as client:
            for empty in (False, True):
                with self.subTest(empty=empty):
                    score = classroom_score()
                    if empty:
                        score['notes'] = []
                    rehearsal = client.start(score)
                    report = client.close(rehearsal)
                    self.assertEqual(report['source_event_count'], 0)
                    self.assertEqual(report['performances'], [])
                    self.assertEqual(report['extra'], [])
                    self.assertEqual(report['matched'], [])
                    expected = [] if empty else [
                        {'part': 'low', 'beat': 4, 'pitch': 48, 'note_index': 1},
                        {'part': 'high', 'beat': 4, 'pitch': 60, 'note_index': 0},
                    ]
                    self.assertEqual(report['missing'], expected)

    def test_c7_archive_restart_with_new_revision_and_other_rehearsal(self):
        with self.service() as client:
            rehearsal = client.start()
            play_review_example(client, rehearsal)
            original = client.close(rehearsal)
        with self.service() as client:
            new_score = classroom_score()
            new_score['notes'] = [{'part': 'low', 'beat': 5, 'pitch': 50}]
            other = client.start(new_score)
            self.assertNotEqual(client.close(other)['score_version'], original['score_version'])
            self.assertEqual(client.review(rehearsal), original)
            self.assertEqual(client.close(rehearsal), original)
        with self.service() as client:
            self.assertEqual(client.review(rehearsal), original)

    def _ordinary_release_review(self, client):
        rehearsal = client.start()
        client.pedal(rehearsal, 'O-start', 'ordinary', 'down')
        voice_id = client.key(rehearsal, 'down', 'high', 60, 4)['voice_id']
        released = client.key(rehearsal, 'up', 'high', 60, 4, voice_id=voice_id)
        error = client.close(rehearsal, status=409)
        self.assertEqual(error['error'], 'rehearsal_not_ready')
        self.assertEqual(error['details']['blockers'], ['voices_sounding', 'pedals_down'])
        self.assertEqual(client.review(rehearsal, status=409)['error'], 'review_not_ready')
        self.assertEqual(client.call('GET', f'/rehearsals/{rehearsal}')['status'], 'open')
        held, = client.voices(rehearsal)
        self.assertEqual(held['reasons'], ['ordinary'])
        stopped = client.pedal(rehearsal, 'O-stop', 'ordinary', 'up')
        report = client.close(rehearsal)
        self.assertEqual(client.review(rehearsal), report)
        return rehearsal, released, stopped, report

    def test_c8_no_close_while_a_pedal_holds_a_voice(self):
        with self.service() as client:
            rehearsal, _, _, _ = self._ordinary_release_review(client)
            self.assertEqual(client.call('GET', f'/rehearsals/{rehearsal}')['status'], 'closed')

    def test_c8_end_provenance_after_final_pedal_release(self):
        with self.service() as client:
            rehearsal, released, stopped, report = self._ordinary_release_review(client)
            performed, = report['performances']
            self.assertEqual(performed['released_sequence'], released['sequence'])
            self.assertEqual(performed['ended_sequence'], stopped['source_sequence'])
            self.assertEqual(performed['end_cause'], {'kind': 'pedal', 'sequence': 4, 'operation_id': 'O-stop'})
            self.assertEqual(performed['hold_provenance'], [
                {'reason': 'ordinary', 'pedal_operation_id': 'O-start', 'pedal_sequence': 1,
                 'added_sequence': 2, 'removed_sequence': 4, 'release_operation_id': 'O-stop'},
            ])
            self.assertEqual((performed['started_sequence'], performed['released_sequence'], performed['ended_sequence']), (2, 3, 4))
        with self.service() as client:
            self.assertEqual(client.review(rehearsal), report)

    def test_c8_pending_operation_requires_actual_source_fact(self):
        delivery = InterruptedDelivery(self.database)
        with self.service(delivery=delivery) as client:
            rehearsal = client.start()
            delivery.before(rehearsal, 'S-down')
            pending = client.pedal(rehearsal, 'S-down', 'selective', 'down', status=202)
            error = client.close(rehearsal, status=409)
            self.assertEqual(error['details'], {'blockers': ['pending_operations'], 'pending_operations': ['S-down']})
            self.assertEqual(client.operation(rehearsal, 'S-down', status=202), pending)
            self.assertEqual(client.review(rehearsal, status=409)['error'], 'review_not_ready')
            accepted = client.pedal(rehearsal, 'S-down', 'selective', 'down')
            self.assertEqual(accepted['source_sequence'], 1)
            self.assertEqual(accepted['locked_voice_ids'], [])
            delivery.after(rehearsal, 'S-up')
            self.assertEqual(client.pedal(rehearsal, 'S-up', 'selective', 'up', status=202)['status'], 'pending')
        with self.service() as client:
            self.assertEqual(client.close(rehearsal)['source_event_count'], 2)
            self.assertEqual(client.operation(rehearsal, 'S-up')['source_sequence'], 2)

    def test_c8_silent_pedal_still_prevents_close(self):
        with self.service() as client:
            rehearsal = client.start()
            client.pedal(rehearsal, 'S-down', 'selective', 'down')
            self.assertEqual(client.voices(rehearsal), [])
            self.assertEqual(client.close(rehearsal, status=409)['details']['blockers'], ['pedals_down'])
            client.pedal(rehearsal, 'S-up', 'selective', 'up')
            self.assertEqual(client.close(rehearsal)['performances'], [])

    def test_c8_closed_actions_are_rejected_and_old_receipt_survives(self):
        with self.service() as client:
            rehearsal = client.start()
            receipt = client.pedal(rehearsal, 'S-down', 'selective', 'down')
            client.pedal(rehearsal, 'S-up', 'selective', 'up')
            frozen = client.close(rehearsal)
            self.assertEqual(client.key(rehearsal, 'down', 'high', 60, 4, status=409)['error'], 'rehearsal_closed')
            self.assertEqual(client.pedal(rehearsal, 'new', 'ordinary', 'down', status=409)['error'], 'rehearsal_closed')
            self.assertEqual(client.operation(rehearsal, 'new', status=404)['error'], 'operation_not_found')
            self.assertEqual(client.pedal(rehearsal, 'S-down', 'selective', 'down'), receipt)
            self.assertEqual(client.review(rehearsal), frozen)
            self.assertEqual(frozen['source_event_count'], 2)
