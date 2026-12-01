import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.scenario import (classroom_assignments, classroom_score, play_review_example,
                            running_service)


def main():
    score = classroom_score()
    assignments = classroom_assignments()
    with TemporaryDirectory(prefix='rehearsal-demo-') as directory:
        database = Path(directory) / 'classroom.sqlite3'
        with running_service(database) as client:
            version = client.publish(score)['score_version']
            opened = client.open(version, assignments)
            rehearsal_id = opened['rehearsal_id']
            play_review_example(client, rehearsal_id)
            signed = client.close(rehearsal_id)
        with running_service(database) as client:
            review = client.review(rehearsal_id)

    expected = {'missing': [{'part': 'low', 'beat': 4, 'pitch': 48, 'note_index': 1}],
                'extra_voice_ids': [4], 'performed_voice_ids': [2, 4]}
    actual = {'missing': signed['missing'], 'extra_voice_ids': [item['voice_id'] for item in signed['extra']],
              'performed_voice_ids': [item['voice_id'] for item in signed['performances']]}
    downstream_expected = {'same_review': True, 'ended_sequences': [7, 8], 'end_operations': ['O-up', 'S-up']}
    downstream_actual = {'same_review': review == signed,
                         'ended_sequences': [item['ended_sequence'] for item in review['performances']],
                         'end_operations': [item['end_cause']['operation_id'] for item in review['performances']]}
    if actual != expected or downstream_actual != downstream_expected:
        raise AssertionError({'expected': expected, 'actual': actual,
                              'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual})
    print(json.dumps(review, ensure_ascii=False, indent=2))
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'c7', 'input': {'score': score, 'assignments': assignments, 'events': [
            ['ordinary', 'down', 'O-down'], ['down', 'high', 60, 4], ['up', 'high', 60, 4, 2],
            ['down', 'high', 60, 4], ['selective', 'down', 'S-down'], ['up', 'high', 60, 4, 4],
            ['ordinary', 'up', 'O-up'], ['selective', 'up', 'S-up'],
        ]}, 'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': ['score/expectations.py', 'sound/pedals.py', 'review/performances.py',
                       'review/compare.py', 'review/close.py', 'review/archive.py'],
        'oracle': 'At beat 4 there is one low expectation with zero presses and one high expectation with two presses. The first high consumes it. Only the second high is down at event 5. Releases at 7 and 8 end the first and second voices respectively.',
    }, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
