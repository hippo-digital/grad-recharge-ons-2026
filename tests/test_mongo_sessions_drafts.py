"""MongoDB session and draft adapters against mocked collections.

These check the queries, indexes and error handling. They do not verify
MongoDB behaviour itself (TTL deletion, atomicity, concurrent upserts):
see the pending tests in tests/test_mongo_auth_integration.py.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure

from survey.drafts import DraftStorageError
from survey.mongo_drafts import DRAFT_RETENTION, MemoryDraftStore, MongoDraftStore
from survey.mongo_sessions import MongoSessionStore
from survey.questions import QUESTIONS
from survey.server_sessions import SessionStorageError

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
KEYS = tuple(question["key"] for question in QUESTIONS)


def database_with(collection):
    database = MagicMock()
    database.with_options.return_value = database
    database.__getitem__.return_value = collection
    return database


# Sessions


def test_session_store_creates_ttl_index_and_stores_only_the_hash():
    collection = MagicMock()
    store = MongoSessionStore(database_with(collection))

    collection.create_index.assert_called_once_with(
        "expires_at", expireAfterSeconds=0, name="session_absolute_expiry"
    )
    store.create("hash", "participant", NOW, NOW + timedelta(hours=2), NOW)
    document = collection.insert_one.call_args.args[0]
    assert document["_id"] == "hash"
    assert set(document) == {
        "_id",
        "participant_id",
        "created_at",
        "expires_at",
        "idle_expires_at",
    }


def test_session_lookup_checks_both_expiries_and_moves_idle_expiry():
    collection = MagicMock()
    collection.find_one_and_update.return_value = {"participant_id": "p"}
    store = MongoSessionStore(database_with(collection))
    later = NOW + timedelta(minutes=30)

    assert store.find_active("hash", NOW, later) == "p"
    query, update = collection.find_one_and_update.call_args.args
    assert query == {
        "_id": "hash",
        "expires_at": {"$gt": NOW},
        "idle_expires_at": {"$gt": NOW},
    }
    assert update == {"$set": {"idle_expires_at": later}}
    kwargs = collection.find_one_and_update.call_args.kwargs
    assert kwargs["return_document"] is ReturnDocument.AFTER


def test_session_lookup_of_missing_or_malformed_record():
    collection = MagicMock()
    store = MongoSessionStore(database_with(collection))
    collection.find_one_and_update.return_value = None
    assert store.find_active("hash", NOW, NOW) is None
    collection.find_one_and_update.return_value = {"participant_id": 42}
    assert store.find_active("hash", NOW, NOW) is None


@pytest.mark.parametrize(
    ("method", "args", "driver_call"),
    [
        ("create", ("h", "p", NOW, NOW, NOW), "insert_one"),
        ("find_active", ("h", NOW, NOW), "find_one_and_update"),
        ("delete", ("h",), "delete_one"),
    ],
)
def test_session_driver_errors_become_storage_errors(method, args, driver_call):
    collection = MagicMock()
    getattr(collection, driver_call).side_effect = OperationFailure("quotes p and h")
    store = MongoSessionStore(database_with(collection))

    with pytest.raises(SessionStorageError) as raised:
        getattr(store, method)(*args)
    assert "quotes" not in str(raised.value)


def test_session_index_failure_is_a_storage_error():
    collection = MagicMock()
    collection.create_index.side_effect = OperationFailure("denied")
    with pytest.raises(SessionStorageError):
        MongoSessionStore(database_with(collection))


# Drafts


def make_draft_store(collection, clock=lambda: NOW):
    return MongoDraftStore(database_with(collection), KEYS, clock=clock)


def test_draft_store_indexes():
    collection = MagicMock()
    make_draft_store(collection)

    calls = collection.create_index.call_args_list
    assert calls[0].args[0] == [("survey_id", 1), ("participant_id", 1)]
    assert calls[0].kwargs["unique"] is True
    assert calls[1].args[0] == "expires_at"
    assert calls[1].kwargs["expireAfterSeconds"] == 0


def test_save_answer_sets_one_field_atomically_and_refreshes_expiry():
    collection = MagicMock()
    store = make_draft_store(collection)

    store.save_answer("s", "p", "worthwhile", 8)

    collection.delete_one.assert_called_once_with(
        {"survey_id": "s", "participant_id": "p", "expires_at": {"$lte": NOW}}
    )
    owner, update = collection.update_one.call_args.args
    assert owner == {"survey_id": "s", "participant_id": "p"}
    assert update["$set"] == {
        "answers.worthwhile": 8,
        "updated_at": NOW,
        "expires_at": NOW + DRAFT_RETENTION,
    }
    assert update["$setOnInsert"] == {"created_at": NOW}
    assert collection.update_one.call_args.kwargs["upsert"] is True


def test_concurrent_first_saves_retry_after_duplicate_key():
    collection = MagicMock()
    collection.update_one.side_effect = [DuplicateKeyError("race"), MagicMock()]
    store = make_draft_store(collection)

    store.save_answer("s", "p", "anxiety", 3)

    assert collection.update_one.call_count == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("answers.x", 1),
        ("$where", 1),
        ("unknown", 1),
        ("anxiety", 11),
        ("anxiety", -1),
        ("anxiety", "5"),
        ("anxiety", True),
        ("anxiety", 5.0),
    ],
)
def test_save_answer_refuses_unknown_keys_and_invalid_values(key, value):
    collection = MagicMock()
    store = make_draft_store(collection)

    with pytest.raises(ValueError):
        store.save_answer("s", "p", key, value)
    collection.update_one.assert_not_called()


def test_get_answers_ignores_expired_and_malformed_values():
    collection = MagicMock()
    collection.find_one.return_value = {
        "answers": {"anxiety": 3, "happiness": "7", "unknown": 1, "worthwhile": 12}
    }
    store = make_draft_store(collection)

    assert store.get_answers("s", "p") == {"anxiety": 3}
    query = collection.find_one.call_args.args[0]
    assert query == {
        "survey_id": "s",
        "participant_id": "p",
        "expires_at": {"$gt": NOW},
    }


def test_get_answers_without_a_draft():
    collection = MagicMock()
    collection.find_one.return_value = None
    assert make_draft_store(collection).get_answers("s", "p") == {}


@pytest.mark.parametrize(
    ("method", "args", "driver_call"),
    [
        ("get_answers", ("s", "p"), "find_one"),
        ("save_answer", ("s", "p", "anxiety", 1), "update_one"),
        ("clear", ("s", "p"), "delete_one"),
    ],
)
def test_draft_driver_errors_become_draft_storage_errors(method, args, driver_call):
    collection = MagicMock()
    getattr(collection, driver_call).side_effect = OperationFailure("quotes p")
    store = make_draft_store(collection)

    with pytest.raises(DraftStorageError) as raised:
        getattr(store, method)(*args)
    assert "quotes" not in str(raised.value)


def test_clear_deletes_only_this_participants_draft():
    collection = MagicMock()
    make_draft_store(collection).clear("s", "p")
    collection.delete_one.assert_called_once_with(
        {"survey_id": "s", "participant_id": "p"}
    )


def test_memory_draft_store_matches_the_contract():
    now = [NOW]
    store = MemoryDraftStore(KEYS, clock=lambda: now[0])
    store.save_answer("s", "a", "anxiety", 1)
    store.save_answer("s", "b", "anxiety", 9)

    assert store.get_answers("s", "a") == {"anxiety": 1}
    assert store.get_answers("s", "b") == {"anxiety": 9}
    now[0] += DRAFT_RETENTION
    assert store.get_answers("s", "a") == {}
    store.save_answer("s", "a", "happiness", 2)
    assert store.get_answers("s", "a") == {"happiness": 2}  # no stale answers
    with pytest.raises(ValueError):
        store.save_answer("s", "a", "nope", 1)
