import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.scenario import running_service


def expect(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def open_rehearsal(client, part, beat, student):
    score = client.publish({
        "parts": [{"name": part, "min_pitch": 55, "max_pitch": 65}],
        "notes": [{"part": part, "beat": beat, "pitch": 60}],
    })
    assignments = [{"student": student, "part": part}]
    return client.open(score["score_version"], assignments)["rehearsal_id"]


def main():
    with TemporaryDirectory(prefix="classroom-carry-") as directory:
        database = Path(directory) / "classroom.sqlite3"
        with running_service(database) as client:
            a = open_rehearsal(client, "high", 4, "Yu")
            b = open_rehearsal(client, "low", 8, "Lin")
            original = client.key(a, "down", "high", 60, 4)["voice_id"]
            a_pedal = client.pedal(a, "A-S-down", "selective", "down")
            expect(a_pedal["locked_voice_ids"], [original], "source selective capture")
            client.pedal(b, "B-O-down", "ordinary", "down")
            route = f"/rehearsals/{a}/carry"
            body = {"carry_id": "lesson-note", "voice_id": original,
                    "target_rehearsal_id": b, "target_part": "low", "target_beat": 8}
            carried = client.call("POST", route, body)
            local = carried["target_voice_id"]
            expect(carried["source_sequence"], 3, "source transfer sequence")
            expect(carried["target_sequence"], 2, "target transfer sequence")
            expect(client.voices(a), [], "source stopped")
            expect([(v["voice_id"], set(v["reasons"])) for v in client.voices(b)],
                   [(local, {"key", "ordinary"})], "target holds")
            client.key(b, "up", "low", 60, 8, voice_id=local, status=409)
            client.pedal(a, "A-S-up", "selective", "up")
            source_review = client.close(a)
            onset, = source_review["performances"]
            expect(source_review["matched"], [{"note_index": 0, "voice_id": original}],
                   "source onset credit")
            expect(onset["released_sequence"], None, "source has no physical release")
            expect(onset["ended_sequence"], carried["source_sequence"], "source ending")
            expect(onset["end_cause"]["kind"], "carry_out", "source ending kind")
            expect(onset["end_cause"]["carry_id"], body["carry_id"], "source carry reference")

        with running_service(database) as client:
            expect(client.call("POST", route, body), carried, "original carry receipt")
            client.call("POST", route, {**body, "target_beat": 9}, status=409)
            expect(client.operation(a, "A-S-down"), a_pedal, "original pedal receipt")
            release = client.key(a, "up", "high", 60, 9, voice_id=original)
            expect((release["rehearsal_id"], release["voice_id"], release["sequence"]),
                   (b, local, 3), "forwarded physical release")
            expect([(v["voice_id"], v["reasons"]) for v in release["voices"]],
                   [(local, ["ordinary"])], "ordinary pedal after physical release")
            client.key(a, "up", "high", 60, 9, voice_id=original, status=409)
            stop = client.pedal(b, "B-O-up", "ordinary", "up")
            target_review = client.close(b)
            continuation, = target_review["continuations"]
            expect(continuation["carry"], carried, "target carry reference")
            expect((continuation["voice_id"], continuation["released_sequence"],
                    continuation["ended_sequence"], continuation["end_cause"]["operation_id"]),
                   (local, release["sequence"], stop["source_sequence"], "B-O-up"),
                   "target release and ending provenance")
            expect((target_review["performances"], target_review["matched"], target_review["extra"]),
                   ([], [], []), "no target onset")
            expect(target_review["missing"], [{"note_index": 0, "part": "low", "beat": 8, "pitch": 60}],
                   "unplayed target score note")
            expect(client.review(a), source_review, "source archive after target completion")

    print(json.dumps({"carry": carried, "release": release, "source_review": source_review,
                      "target_review": target_review}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
