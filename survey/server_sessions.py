"""Revocable, expiring server-side sessions for signed-in participants.

This module does not know how a participant signed in. Any sign-in method
(today a reusable invitation link, survey/invitation_routes.py) calls
ServerSessionIdentity.start_session() once it has verified who the
participant is. The questionnaire then reads the participant ID through
the ParticipantIdentity interface (survey/participant_identity.py).

What the browser holds
    Only a random 256-bit session reference, inside Flask's signed session
    cookie. The cookie's signature proves the app issued it, but not that the
    session is still valid, so the reference is always looked up on the
    server. The participant ID is never placed in the cookie.

What the server holds
    One record per session, keyed by the SHA-256 hash of the reference, so a
    copy of the session collection cannot be replayed as cookies. The record
    holds the participant ID and the absolute and idle expiry times.

Signing out deletes the record. A replayed copy of the old cookie then
identifies nobody.

The lifetimes below are provisional values for this integration candidate.
They have not been agreed with the stakeholders (see docs/data-privacy.md).
"""

import hashlib
import hmac
import logging
import secrets
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol

from flask import g, session

from survey.participant_identity import SessionRevocationError
from survey.survey_state import error_types

logger = logging.getLogger(__name__)

# Provisional, not stakeholder-approved.
SESSION_ABSOLUTE_LIFETIME = timedelta(hours=2)
SESSION_IDLE_TIMEOUT = timedelta(minutes=30)

SESSION_KEY = "_participant_session"
_REFERENCE_BYTES = 32
_CACHE_ATTRIBUTE = "_server_session_lookup"


class SessionStorageError(Exception):
    """The session store failed, or its result is unknown.

    Messages are fixed strings: never put a reference, hash or participant ID
    in them.
    """


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def hash_reference(reference: str) -> str:
    """The value stored on the server for a browser's session reference."""
    return hashlib.sha256(reference.encode()).hexdigest()


class SessionStore(Protocol):
    """Server-side session records. Every method raises SessionStorageError."""

    def create(
        self,
        reference_hash: str,
        participant_id: str,
        created_at: datetime,
        expires_at: datetime,
        idle_expires_at: datetime,
    ) -> None: ...

    def find_active(
        self, reference_hash: str, now: datetime, idle_expires_at: datetime
    ) -> str | None:
        """Return the participant ID of an unexpired session, or None.

        A session is active only if now is before both its absolute and its
        idle expiry. An active session's idle expiry is moved to
        idle_expires_at.
        """
        ...

    def delete(self, reference_hash: str) -> None:
        """Delete the session. Deleting a missing session is not an error."""
        ...


class ServerSessionIdentity:
    """ParticipantIdentity backed by a SessionStore.

    store_factory returns the store. It is called on each use, so a store
    that could not be created (for example MongoDB is unreachable) is tried
    again on the next request rather than cached as a failure.
    """

    def __init__(
        self,
        store_factory: Callable[[], SessionStore],
        *,
        absolute_lifetime: timedelta = SESSION_ABSOLUTE_LIFETIME,
        idle_timeout: timedelta = SESSION_IDLE_TIMEOUT,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store_factory = store_factory
        self.absolute_lifetime = absolute_lifetime
        self.idle_timeout = idle_timeout
        self._clock = clock
        self._lock = threading.Lock()

    @property
    def test_only(self) -> bool:
        # The journey refuses test-only components outside testing; inherit
        # the store's marker so an in-memory test store is refused too.
        return bool(getattr(self._peek_store(), "test_only", False))

    @property
    def local_demo_only(self) -> bool:
        return bool(getattr(self._peek_store(), "local_demo_only", False))

    def _peek_store(self):
        # Only stores already built are inspected; never connect here.
        return getattr(self._store_factory, "built_store", None)

    def _store(self) -> SessionStore:
        try:
            return self._store_factory()
        except SessionStorageError:
            raise
        except Exception as exc:
            raise SessionStorageError("Session storage is unavailable") from exc

    @staticmethod
    def _reference_from_cookie() -> str | None:
        reference = session.get(SESSION_KEY)
        if not isinstance(reference, str) or not 32 <= len(reference) <= 128:
            return None
        return reference

    def start_session(
        self, participant_id: str, not_after: datetime | None = None
    ) -> None:
        """Start a new session for a verified participant.

        Clears the browser's previous session first (and revokes it on the
        server if possible), so a reference set before sign-in can never be
        reused after it: this prevents session fixation. Also discards the
        old form token. Raises SessionStorageError if the new session could
        not be stored; the browser is then left signed out.

        not_after caps the session, for example at the expiry of the
        invitation that signed the participant in.
        """
        if not isinstance(participant_id, str) or not participant_id:
            raise ValueError("A verified participant ID is required")
        old_reference = self._reference_from_cookie()
        session.clear()
        g.pop(_CACHE_ATTRIBUTE, None)
        store = self._store()
        if old_reference is not None:
            try:
                store.delete(hash_reference(old_reference))
            except SessionStorageError as exc:
                logger.warning(
                    "Could not revoke a previous session at sign-in (%s)",
                    error_types(exc),
                )
        now = self._clock()
        expires_at = now + self.absolute_lifetime
        if not_after is not None:
            if not_after <= now:
                raise ValueError("The sign-in has already expired")
            expires_at = min(expires_at, not_after)
        reference = secrets.token_urlsafe(_REFERENCE_BYTES)
        store.create(
            hash_reference(reference),
            participant_id,
            created_at=now,
            expires_at=expires_at,
            idle_expires_at=min(now + self.idle_timeout, expires_at),
        )
        session[SESSION_KEY] = reference

    def current_participant_id(self) -> str | None:
        reference = self._reference_from_cookie()
        if reference is None:
            return None
        # Several checks run per request (the Sign out control, then the
        # page). Look the session up once per request.
        cached = g.get(_CACHE_ATTRIBUTE)
        if cached is not None and hmac.compare_digest(cached[0], reference):
            return cached[1]
        now = self._clock()
        participant_id = self._store().find_active(
            hash_reference(reference), now, now + self.idle_timeout
        )
        if not isinstance(participant_id, str) or not participant_id:
            participant_id = None
        g.setdefault(_CACHE_ATTRIBUTE, (reference, participant_id))
        return participant_id

    def end_session(self) -> None:
        """Delete this browser's server-side session (see ParticipantIdentity)."""
        reference = self._reference_from_cookie()
        g.pop(_CACHE_ATTRIBUTE, None)
        if reference is None:
            return
        try:
            self._store().delete(hash_reference(reference))
        except Exception:
            # No message, cause or context that could carry the reference.
            raise SessionRevocationError("Session revocation failed") from None


class MemorySessionStore:
    """Thread-safe, process-local SessionStore.

    For tests and the local demonstration only (survey/local_demo.py). The
    app refuses it outside debug or testing mode.
    """

    local_demo_only = True

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.records: dict[str, dict] = {}
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise SessionStorageError("Simulated session storage failure")

    def create(
        self, reference_hash, participant_id, created_at, expires_at, idle_expires_at
    ) -> None:
        self._check()
        with self._lock:
            self.records[reference_hash] = {
                "participant_id": participant_id,
                "created_at": created_at,
                "expires_at": expires_at,
                "idle_expires_at": idle_expires_at,
            }

    def find_active(self, reference_hash, now, idle_expires_at) -> str | None:
        self._check()
        with self._lock:
            record = self.records.get(reference_hash)
            if record is None:
                return None
            if now >= record["expires_at"] or now >= record["idle_expires_at"]:
                del self.records[reference_hash]
                return None
            record["idle_expires_at"] = idle_expires_at
            return record["participant_id"]

    def delete(self, reference_hash) -> None:
        self._check()
        with self._lock:
            self.records.pop(reference_hash, None)


def fixed_store(store) -> Callable[[], SessionStore]:
    """A store_factory that always returns the same, already-built store."""

    def factory():
        return store

    factory.built_store = store
    return factory
