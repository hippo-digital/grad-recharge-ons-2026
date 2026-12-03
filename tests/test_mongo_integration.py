"""Real replica-set tests, enabled only by SURVEY_TEST_MONGODB_URI."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from pymongo import MongoClient

from survey.mongo_survey_state import MongoSurveyStateStore
from survey.survey_state import SurveyOutcome


@pytest.fixture
def mongo_store():
    uri = os.environ.get("SURVEY_TEST_MONGODB_URI")
    if not uri:
        pytest.skip("SURVEY_TEST_MONGODB_URI is not configured")
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    database_name = f"survey_state_test_{uuid4().hex}"
    database = client[database_name]
    try:
        store = MongoSurveyStateStore(database)
        yield store, database
    finally:
        client.drop_database(database_name)
        client.close()


def test_real_persistence_closed_reopen_and_immutable_submission(mongo_store):
    store, database = mongo_store
    store.set_open("s", True)
    assert (
        store.submit_final_answers("s", "p", {"q": "original"})
        is SurveyOutcome.SUBMITTED
    )
    store.set_open("s", False)
    assert store.is_completed("s", "p")
    assert (
        store.submit_final_answers("s", "p", {"q": "changed"})
        is SurveyOutcome.COMPLETED
    )
    assert store.submit_final_answers("s", "other", {"q": "x"}) is SurveyOutcome.CLOSED
    store.set_open("s", True)
    assert (
        store.submit_final_answers("s", "p", {"q": "changed"})
        is SurveyOutcome.COMPLETED
    )
    assert database.survey_submissions.find_one(
        {"survey_id": "s", "participant_id": "p"}
    )["answers"] == {"q": "original"}
    assert MongoSurveyStateStore(database).is_completed("s", "p")


def test_real_simultaneous_submissions_only_one_wins(mongo_store):
    store, database = mongo_store
    store.set_open("s", True)
    barrier = Barrier(2)

    def submit(answer):
        barrier.wait(timeout=10)
        return store.submit_final_answers("s", "p", {"q": answer})

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(submit, ["first", "second"]))
    assert outcomes.count(SurveyOutcome.SUBMITTED) == 1
    assert outcomes.count(SurveyOutcome.COMPLETED) == 1
    assert (
        database.survey_submissions.count_documents(
            {"survey_id": "s", "participant_id": "p"}
        )
        == 1
    )


def test_real_closure_and_submission_race(mongo_store):
    store, database = mongo_store
    store.set_open("s", True)
    barrier = Barrier(2)

    def submit():
        barrier.wait(timeout=10)
        return store.submit_final_answers("s", "p", {"q": "answer"})

    def close():
        barrier.wait(timeout=10)
        store.set_open("s", False)

    with ThreadPoolExecutor(max_workers=2) as pool:
        submission = pool.submit(submit)
        closure = pool.submit(close)
        outcome = submission.result(timeout=30)
        closure.result(timeout=30)

    assert outcome in (SurveyOutcome.SUBMITTED, SurveyOutcome.CLOSED)
    assert not store.is_open("s")
    count = database.survey_submissions.count_documents(
        {"survey_id": "s", "participant_id": "p"}
    )
    assert count == (1 if outcome is SurveyOutcome.SUBMITTED else 0)
    assert (
        store.submit_final_answers("s", "another", {"q": "answer"})
        is SurveyOutcome.CLOSED
    )
