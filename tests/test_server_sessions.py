"""ServerSessionIdentity against the ParticipantIdentity contract.

Independent of the sign-in method: sessions are started directly, as any
future sign-in method would do after verifying the participant.
"""

import secrets
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

from survey.participant_identity import SessionRevocationError
from survey.server_sessions import (
    SESSION_KEY,
    MemorySessionStore,
    ServerSessionIdentity,
    SessionStorageError,
    fixed_store,
    hash_reference,
)


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def parts():
    app = Flask(__name__)
    app.secret_key = secrets.token_hex(32)
    store = MemorySessionStore()
    clock = Clock()
    identity = ServerSessionIdentity(fixed_store(store), clock=clock)
    return app, store, clock, identity


def test_start_and_read_a_session(parts):
    app, store, _, identity = parts
    with app.test_request_context():
        identity.start_session("participant")
        from flask import session

        reference = session[SESSION_KEY]
        assert identity.current_participant_id() == "participant"
    assert list(store.records) == [hash_reference(reference)]
    assert len(reference) >= 43


def test_end_session_is_safe_without_a_session(parts):
    app, store, _, identity = parts
    with app.test_request_context():
        identity.end_session()
        assert identity.current_participant_id() is None


def test_end_session_deletes_the_record(parts):
    app, store, _, identity = parts
    with app.test_request_context():
        identity.start_session("participant")
        identity.end_session()
        assert identity.current_participant_id() is None
    assert store.records == {}


def test_revocation_failure_raises_without_the_reference(parts):
    app, store, _, identity = parts
    with app.test_request_context():
        identity.start_session("participant")
        store.fail = True
        with pytest.raises(SessionRevocationError) as raised:
            identity.end_session()
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__
    assert str(raised.value) == "Session revocation failed"


def test_lookup_failure_is_a_storage_error(parts):
    app, store, _, identity = parts
    with app.test_request_context():
        from flask import session

        session[SESSION_KEY] = "x" * 43
        store.fail = True
        with pytest.raises(SessionStorageError):
            identity.current_participant_id()


def test_unavailable_store_factory_is_a_storage_error():
    app = Flask(__name__)
    app.secret_key = secrets.token_hex(32)

    def factory():
        raise RuntimeError("mongodb://user:secret@host")

    identity = ServerSessionIdentity(factory)
    with app.test_request_context():
        from flask import session

        session[SESSION_KEY] = "y" * 43
        with pytest.raises(SessionStorageError) as raised:
            identity.current_participant_id()
    assert "secret" not in str(raised.value)


@pytest.mark.parametrize("value", [None, "", "short", 12345, ["list"], "z" * 500])
def test_malformed_references_are_ignored_without_storage(parts, value):
    app, store, _, identity = parts
    store.fail = True
    with app.test_request_context():
        from flask import session

        session[SESSION_KEY] = value
        assert identity.current_participant_id() is None


def test_one_lookup_per_request(parts):
    app, store, clock, identity = parts
    calls = []
    original = store.find_active

    def counting(*args):
        calls.append(args)
        return original(*args)

    store.find_active = counting
    with app.test_request_context():
        identity.start_session("participant")
        identity.current_participant_id()
        identity.current_participant_id()
    assert len(calls) == 1


def test_expiry_values_are_provisional_defaults(parts):
    _, _, _, identity = parts
    assert identity.absolute_lifetime == timedelta(hours=2)
    assert identity.idle_timeout == timedelta(minutes=30)


def test_store_marker_is_inherited_for_the_journey_checks():
    store = MemorySessionStore()
    identity = ServerSessionIdentity(fixed_store(store))
    assert identity.local_demo_only is True
    assert identity.test_only is False
