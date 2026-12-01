from dataclasses import asdict
import sqlite3

from review.archive import FrozenReview, get_review, save_frozen_review
from review.compare import compare_onsets
from review.performances import build_continuations, build_performances
from review.reconcile import collect_close_facts
from session.lifecycle import mark_closed
from session.listing import read_session_context
from session.storage import ServiceError, write_transaction


def close_session(db: sqlite3.Connection, rehearsal_id: int) -> FrozenReview:
    with write_transaction(db):
        context = read_session_context(db, rehearsal_id)
        if context.rehearsal.status == 'closed':
            return get_review(db, rehearsal_id)
        readiness = collect_close_facts(db, rehearsal_id)
        if readiness.facts is None:
            raise ServiceError(409, 'rehearsal_not_ready', 'Rehearsal cannot be closed yet',
                               blockers=readiness.blockers, pending_operations=readiness.pending_operations)
        facts = readiness.facts
        performances = build_performances(facts, context.score.parts)
        comparison = compare_onsets(context.score.expectations, performances)
        continuations = build_continuations(db, facts, context.score.parts, rehearsal_id)
        review = FrozenReview(
            rehearsal_id, context.score.score_version, len(facts.events),
            [asdict(item) for item in context.rehearsal.assignments],
            [asdict(item) for item in performances],
            [{'note_index': index, 'voice_id': voice_id} for index, voice_id in comparison.matched],
            [asdict(item) for item in comparison.missing],
            [asdict(item) for item in comparison.extra],
            list(continuations),
        )
        save_frozen_review(db, review)
        mark_closed(db, rehearsal_id)
        return review
