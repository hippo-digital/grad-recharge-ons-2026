"""Sign-in with a participant ID and access code: the seam between Isaac's
participant accounts and our server-side sessions.

Isaac's feature/access-code-sign-in (6e200cf) gives each participant a
random ID and a 16-character access code. The participants collection
stores only an Argon2id hash of the code (survey/auth/participants.py). The
recruitment company emails each participant a reusable sign-in link,
/sign-in?participant_id=...&access_code=..., which fills in the form. The
survey application never asks for or stores an email address.

What this module adds, and what it leaves to Isaac:

- CredentialVerifier: the interface survey/invitation_routes.py calls.
  ParticipantCollectionVerifier implements it with Isaac's authenticate(),
  unchanged, over any collection (MongoDB, or the in-memory one for tests and
  the local demonstration).
- Expiry: invitations are valid for two weeks. Isaac is adding this to the
  participant records; it is not enforced in 6e200cf. When a record carries
  expires_at, the verifier refuses it once passed and caps the session at it.
  Without expires_at there is no expiry. Nothing here sets expires_at.
- Completion: Isaac's route checks the survey_completed flag. Here it is not
  used: whether a participant has submitted is decided by the transactional
  submission record (survey/survey_state.py), which every questionnaire page
  checks. A participant who has submitted can sign in and sees *Already
  completed*.

Invitation lifetime is not session lifetime. The access code works until
it expires; each sign-in starts a separate server-side session
(survey/server_sessions.py): 30 minutes idle, 2 hours at most, and never past
the invitation's expiry.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from survey.auth.participants import authenticate

# The stakeholder-confirmed validity of sign-in details. Not enforced here:
# Isaac is adding expires_at to participant records. Used to check that
# draft retention covers the whole period.
INVITATION_VALIDITY = timedelta(days=14)

# Generous limits on typed input, so very long values never reach Argon2.
MAX_INPUT_LENGTH = 64


class InvitationStorageError(Exception):
    """Participant storage failed or its result is unknown.

    Messages are fixed strings, never containing codes, hashes or IDs.
    """


@dataclass(frozen=True)
class InvitationGrant:
    """A verified participant: who, and when their invitation stops working."""

    participant_id: str
    expires_at: datetime | None = None


class CredentialVerifier(Protocol):
    def verify(self, participant_id: str, access_code: str) -> InvitationGrant | None:
        """Return a grant if the ID and code match a current invitation.

        Must not change the record: the code is reusable. Raises
        InvitationStorageError if storage fails.
        """
        ...


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    # MongoDB returns naive UTC datetimes unless the client is tz_aware.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class ParticipantCollectionVerifier:
    """Isaac's authenticate() over a participants collection."""

    def __init__(
        self,
        collection_factory: Callable[[], object],
        clock: Callable[[], datetime] = utc_now,
        *,
        local_demo_only: bool = False,
    ) -> None:
        self._collection = collection_factory
        self._clock = clock
        # Set for in-memory participants, so the app refuses them outside
        # debug and testing without having to build the collection.
        self.local_demo_only = local_demo_only

    @classmethod
    def in_memory(cls, participants: "MemoryParticipants", clock=utc_now):
        return cls(lambda: participants, clock, local_demo_only=True)

    def verify(self, participant_id, access_code) -> InvitationGrant | None:
        if not all(
            isinstance(value, str) and 0 < len(value) <= MAX_INPUT_LENGTH
            for value in (participant_id, access_code)
        ):
            return None
        try:
            record = authenticate(self._collection(), participant_id, access_code)
        except Exception as exc:
            raise InvitationStorageError("Participant lookup failed") from exc
        if record is None:
            return None
        expires_at = record.get("expires_at")
        if expires_at is not None:
            expires_at = _aware(expires_at)
            if expires_at <= self._clock():
                return None
        return InvitationGrant(record["participant_id"], expires_at)


class MemoryParticipants:
    """An in-memory participants collection for the tests and the local
    demonstration. Holds the same records as MongoDB: no plaintext codes."""

    local_demo_only = True

    def __init__(self, records=()) -> None:
        self._lock = threading.Lock()
        self.records = list(records)
        self.fail = False

    def find_one(self, query):
        if self.fail:
            raise ConnectionError("Simulated participant storage failure")
        with self._lock:
            return next(
                (
                    dict(record)
                    for record in self.records
                    if all(record.get(k) == v for k, v in query.items())
                ),
                None,
            )
