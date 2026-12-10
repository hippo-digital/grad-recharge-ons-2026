"""Test doubles for the participant journey. Never used by the application.

Each double has test_only = True, so create_app refuses it unless TESTING is
set. The participant IDs are fictional.
"""

import secrets

from flask import session

from survey.drafts import DraftStorageError

PARTICIPANT_A = "fictional-participant-a"
PARTICIPANT_B = "fictional-participant-b"
SURVEY_ID = "fictional-survey"


class FixedIdentity:
    """Stands in for verified authentication; tests choose who is signed in."""

    test_only = True

    def __init__(self, participant_id: str | None = PARTICIPANT_A):
        self.participant_id = participant_id

    def current_participant_id(self) -> str | None:
        return self.participant_id

    def end_session(self) -> None:
        self.participant_id = None


class SessionBoundIdentity:
    """Models the contract the real sign-in must meet; not a sign-in method.

    The browser's cookie holds only a random reference. The participant ID
    lives in a server-side record, which end_session() deletes, so a replayed
    copy of an old cookie no longer identifies anyone. Tests start a session
    with sign_in_for_test(); there is no sign-in route.
    """

    test_only = True
    SESSION_KEY = "_test_session_reference"

    def __init__(self):
        self.active: dict[str, str] = {}

    def sign_in_for_test(self, client, participant_id: str) -> None:
        reference = secrets.token_urlsafe(16)
        self.active[reference] = participant_id
        with client.session_transaction() as test_session:
            test_session[self.SESSION_KEY] = reference

    def current_participant_id(self) -> str | None:
        return self.active.get(session.get(self.SESSION_KEY))

    def end_session(self) -> None:
        self.active.pop(session.get(self.SESSION_KEY), None)


class InMemoryDraftStore:
    """Process-local draft answers, isolated per survey and participant."""

    test_only = True

    def __init__(self):
        self.drafts: dict[tuple[str, str], dict[str, int]] = {}
        self.fail = False

    def _check(self):
        if self.fail:
            raise DraftStorageError("Simulated draft storage failure")

    def get_answers(self, survey_id: str, participant_id: str) -> dict[str, int]:
        self._check()
        return dict(self.drafts.get((survey_id, participant_id), {}))

    def save_answer(
        self, survey_id: str, participant_id: str, key: str, value: int
    ) -> None:
        self._check()
        self.drafts.setdefault((survey_id, participant_id), {})[key] = value

    def clear(self, survey_id: str, participant_id: str) -> None:
        self._check()
        self.drafts.pop((survey_id, participant_id), None)
