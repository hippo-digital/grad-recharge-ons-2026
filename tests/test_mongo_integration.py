"""Real MongoDB tests, enabled only by the SURVEY_TEST_MONGODB_* variables.

The guards in tests/mongo_safety.py restrict these tests to the authorised test
database and user, verify privileges before any write and never drop a database.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from survey.mongo_survey_state import MongoSurveyStateStore
from survey.survey_state import SurveyOutcome
from tests.mongo_safety import (
    UnsafeTestDatabase,
    check_configuration,
    guarded_test_database,
)

SURVEY = "integration-test-survey"
PARTICIPANT = "fictional-participant-a"
OTHER_PARTICIPANT = "fictional-participant-b"
ANOTHER_PARTICIPANT = "fictional-participant-c"


@pytest.fixture
def mongo_store():
    try:
        config = check_configuration(os.environ)
    except UnsafeTestDatabase as exc:
        pytest.fail(str(exc), pytrace=False)
    if config is None:
        pytest.skip("SURVEY_TEST_MONGODB_URI is not configured")
    with guarded_test_database(*config) as database:
        yield MongoSurveyStateStore(database), database


def test_real_persistence_closed_reopen_and_immutable_submission(mongo_store):
    store, database = mongo_store
    store.set_open(SURVEY, True)
    assert (
        store.submit_final_answers(SURVEY, PARTICIPANT, {"q": "original"})
        is SurveyOutcome.SUBMITTED
    )
    store.set_open(SURVEY, False)
    assert store.is_completed(SURVEY, PARTICIPANT)
    assert (
        store.submit_final_answers(SURVEY, PARTICIPANT, {"q": "changed"})
        is SurveyOutcome.COMPLETED
    )
    assert (
        store.submit_final_answers(SURVEY, OTHER_PARTICIPANT, {"q": "x"})
        is SurveyOutcome.CLOSED
    )
    store.set_open(SURVEY, True)
    assert (
        store.submit_final_answers(SURVEY, PARTICIPANT, {"q": "changed"})
        is SurveyOutcome.COMPLETED
    )
    assert database.survey_submissions.find_one(
        {"survey_id": SURVEY, "participant_id": PARTICIPANT}
    )["answers"] == {"q": "original"}
    assert MongoSurveyStateStore(database).is_completed(SURVEY, PARTICIPANT)


def test_real_simultaneous_submissions_only_one_wins(mongo_store):
    store, database = mongo_store
    store.set_open(SURVEY, True)
    barrier = Barrier(2)

    def submit(answer):
        barrier.wait(timeout=10)
        return store.submit_final_answers(SURVEY, PARTICIPANT, {"q": answer})

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(submit, ["first", "second"]))
    assert outcomes.count(SurveyOutcome.SUBMITTED) == 1
    assert outcomes.count(SurveyOutcome.COMPLETED) == 1
    assert (
        database.survey_submissions.count_documents(
            {"survey_id": SURVEY, "participant_id": PARTICIPANT}
        )
        == 1
    )


def test_real_closure_and_submission_race(mongo_store):
    store, database = mongo_store
    store.set_open(SURVEY, True)
    barrier = Barrier(2)

    def submit():
        barrier.wait(timeout=10)
        return store.submit_final_answers(SURVEY, PARTICIPANT, {"q": "answer"})

    def close():
        barrier.wait(timeout=10)
        store.set_open(SURVEY, False)

    with ThreadPoolExecutor(max_workers=2) as pool:
        submission = pool.submit(submit)
        closure = pool.submit(close)
        outcome = submission.result(timeout=30)
        closure.result(timeout=30)

    assert outcome in (SurveyOutcome.SUBMITTED, SurveyOutcome.CLOSED)
    assert not store.is_open(SURVEY)
    count = database.survey_submissions.count_documents(
        {"survey_id": SURVEY, "participant_id": PARTICIPANT}
    )
    assert count == (1 if outcome is SurveyOutcome.SUBMITTED else 0)
    assert (
        store.submit_final_answers(SURVEY, ANOTHER_PARTICIPANT, {"q": "answer"})
        is SurveyOutcome.CLOSED
    )
