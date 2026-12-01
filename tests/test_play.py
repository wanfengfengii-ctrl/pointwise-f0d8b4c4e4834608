from tests.scenario import RehearsalCase, voice_ids


class PlayTests(RehearsalCase):
    def test_c3_ordinary_sustain_holds_later_keys(self):
        with self.service() as client:
            rehearsal = client.start()
            down = client.pedal(rehearsal, 'ordinary-down', 'ordinary', 'down')
            self.assertEqual(down['source_sequence'], 1)
            self.assertEqual(down['locked_voice_ids'], [])
            press = client.key(rehearsal, 'down', 'high', 60, 4)
            voice_id = press['voice_id']
            released = client.key(rehearsal, 'up', 'high', 60, 5, voice_id=voice_id)
            self.assertEqual(voice_ids(released['voices']), [voice_id])
            held, = client.voices(rehearsal)
            self.assertEqual(held['reasons'], ['ordinary'])
            self.assertEqual(held['released_sequence'], 3)
            self.assertIsNone(held['ended_sequence'])
            self.assertEqual(client.pedal(rehearsal, 'ordinary-up', 'ordinary', 'up')['source_sequence'], 4)
            self.assertEqual(client.voices(rehearsal), [])

    def test_c4_unknown_release_keeps_live_voice(self):
        with self.service() as client:
            rehearsal = client.start()
            press = client.key(rehearsal, 'down', 'high', 60, 4)
            error = client.key(rehearsal, 'up', 'high', 60, 4, voice_id=999, status=409)
            self.assertEqual(error['error'], 'invalid_key_release')
            self.assertEqual(client.voices(rehearsal), press['voices'])
            self.assertEqual(client.voices(rehearsal, 'low'), [])
            self.assertEqual(client.voices(rehearsal, 'high'), press['voices'])
            self.assertEqual(client.voices(rehearsal, 'other', status=404)['error'], 'part_not_found')
            self.assertEqual(client.voices(999, status=404)['error'], 'rehearsal_not_found')

    def test_c4_rejected_release_does_not_advance_sequence(self):
        with self.service() as client:
            control = client.start()
            first = client.key(control, 'down', 'high', 60, 4)
            control_up = client.key(control, 'up', 'high', 60, 4, voice_id=first['voice_id'])
            rehearsal = client.start()
            press = client.key(rehearsal, 'down', 'high', 60, 4)
            voice_id = press['voice_id']
            for wrong_id, wrong_pitch in ((999, 60), (voice_id, 61)):
                error = client.key(rehearsal, 'up', 'high', wrong_pitch, 4, voice_id=wrong_id, status=409)
                self.assertEqual(error['error'], 'invalid_key_release')
                self.assertEqual(client.voices(rehearsal), press['voices'])
            release = client.key(rehearsal, 'up', 'high', 60, 4, voice_id=voice_id)
            self.assertEqual(release['sequence'], press['sequence'] + 1)
            self.assertEqual(release['sequence'], control_up['sequence'])
            self.assertEqual(release['voices'], [])
            duplicate = client.key(rehearsal, 'up', 'high', 60, 4, voice_id=voice_id, status=409)
            self.assertEqual(duplicate['error'], 'invalid_key_release')
            self.assertEqual(client.close(rehearsal)['source_event_count'], 2)
