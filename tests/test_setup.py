from tests.scenario import RehearsalCase, classroom_assignments, classroom_score


class SetupTests(RehearsalCase):
    def test_c1_pinned_version_and_same_beat_parts(self):
        self._check_pinned_score(restart=False)

    def test_c1_reopen_frozen_version(self):
        self._check_pinned_score(restart=True)

    def _check_pinned_score(self, *, restart):
        with self.service() as client:
            old = client.publish()
            self.assertEqual(old['expectations'], [
                {'beat': 4, 'part': 'low', 'pitch': 48, 'note_index': 1},
                {'beat': 4, 'part': 'high', 'pitch': 60, 'note_index': 0},
            ])
            before = client.open(old['score_version'])
            path = f"/rehearsals/{before['rehearsal_id']}"
            changed = classroom_score()
            changed['notes'][0]['pitch'] = 64
            new = client.publish(changed)
            self.assertGreater(new['score_version'], old['score_version'])
            self.assertEqual(client.open(new['score_version'])['expectations'][1]['pitch'], 64)
            if not restart:
                self.assertEqual(client.call('GET', path), before)
        if restart:
            with self.service() as client:
                actual = client.call('GET', path)
                self.assertEqual(actual, before)
                self.assertEqual(actual['assignments'], classroom_assignments())
                self.assertEqual(client.call('GET', f"/scores/{old['score_version']}"), old)

    def test_c2_out_of_range_is_not_published(self):
        with self.service() as client:
            baseline = client.publish()
            out_of_range = classroom_score()
            out_of_range['notes'][1]['pitch'] = 56
            error = client.publish(out_of_range, status=400)
            self.assertIn('outside low range', error['message'])
            missing = client.call('GET', f"/scores/{baseline['score_version'] + 1}", status=404)
            self.assertEqual(missing['error'], 'score_not_found')
            on_boundary = classroom_score()
            on_boundary['notes'][0]['pitch'] = 56
            on_boundary['notes'][1]['pitch'] = 55
            self.assertEqual(client.publish(on_boundary)['score_version'], baseline['score_version'] + 1)

    def test_c2_invalid_beat_and_unassigned_part(self):
        with self.service() as client:
            version = client.publish()['score_version']
            for invalid in (4.0, True, '4'):
                with self.subTest(beat=invalid):
                    score = classroom_score()
                    score['notes'][0]['beat'] = invalid
                    self.assertEqual(client.publish(score, status=400)['error'], 'invalid_input')
            self.assertEqual(client.call('GET', f'/scores/{version + 1}', status=404)['error'], 'score_not_found')
            error = client.open(version, [{'student': 'Lin', 'part': 'other'}], status=400)
            self.assertIn('absent', error['message'])
            self.assertEqual(client.call('GET', '/rehearsals/1', status=404)['error'], 'rehearsal_not_found')
            self.assertEqual(client.open(version)['rehearsal_id'], 1)
