"""PENDING: real MongoDB tests for server-side sessions and drafts.

Invitation storage is Isaac and Farah's assignment and is tested with it.

Skipped unless MAGIC_LINK_TEST_MONGODB_URI and
MAGIC_LINK_TEST_MONGODB_DATABASE are set. They need a separately authorised
test database and user (tests/mongo_auth_safety.py), which do not exist yet.
They have never been run, so they verify nothing until they are.
Fictional participants only.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest

from survey.mongo_drafts import MongoDraftStore
from survey.mongo_sessions import MongoSessionStore
from survey.questions import QUESTIONS
from tests.mongo_auth_safety import check_configuration, guarded_test_database
from tests.mongo_safety import UnsafeTestDatabase

KEYS = tuple(question["key"] for question in QUESTIONS)


@pytest.fixture
def database():
    try:
        config = check_configuration(os.environ)
    except UnsafeTestDatabase as exc:
        pytest.fail(str(exc), pytrace=False)
    if config is None:
        pytest.skip("PENDING: MAGIC_LINK_TEST_MONGODB_URI is not configured")
    with guarded_test_database(*config) as database:
        yield database


def now():
    return datetime.now(timezone.utc)


def test_real_session_expiry_and_deletion(database):
    sessions = MongoSessionStore(database)
    start = now()
    sessions.create("hash", "p", start, start + timedelta(hours=2), start)
    assert sessions.find_active("hash", start - timedelta(seconds=1), start) == "p"
    assert sessions.find_active("hash", start + timedelta(seconds=1), start) is None
    sessions.delete("hash")
    assert database.participant_sessions.count_documents({}) == 0


def test_real_concurrent_draft_saves_keep_every_answer(database):
    drafts = MongoDraftStore(database, KEYS)
    barrier = Barrier(len(KEYS))

    def save(key):
        barrier.wait(timeout=10)
        drafts.save_answer("survey", "p", key, 5)

    with ThreadPoolExecutor(max_workers=len(KEYS)) as pool:
        list(pool.map(save, KEYS))

    assert drafts.get_answers("survey", "p") == {key: 5 for key in KEYS}
    assert database.survey_drafts.count_documents({}) == 1
