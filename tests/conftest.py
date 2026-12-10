import os

# survey.database needs a connection string when it is imported. Tests use a
# local one that is never contacted, so they never touch the real database.
os.environ["MONGODB_URI"] = "mongodb://localhost:27017"

from collections.abc import Mapping

import pytest

from survey import create_app
from survey.survey_state import SurveyOutcome

pytest_plugins = ["pytester"]


@pytest.fixture
def app():
    return create_app({"TESTING": True, "SECRET_KEY": "test-secret-key"})


@pytest.fixture
def client(app):
    return app.test_client()


class FakeStore:
    """In-memory SurveyStateStore double; does not model MongoDB concurrency."""

    test_only = True  # create_app refuses it unless TESTING is set

    def __init__(self):
        self.open = True
        self.submissions: dict[tuple[str, str], dict[str, object]] = {}

    def is_open(self, survey_id: str) -> bool:
        return self.open

    def is_completed(self, survey_id: str, participant_id: str) -> bool:
        return (survey_id, participant_id) in self.submissions

    def submit_final_answers(
        self, survey_id: str, participant_id: str, answers: Mapping[str, object]
    ):
        key = (survey_id, participant_id)
        if key in self.submissions:
            return SurveyOutcome.COMPLETED
        if not self.open:
            return SurveyOutcome.CLOSED
        self.submissions[key] = dict(answers)
        return SurveyOutcome.SUBMITTED


@pytest.fixture
def fake_store():
    return FakeStore()


@pytest.fixture
def sign_in_harness():
    """The real invitation-link sign-in with in-memory services, for
    tests/test_log_privacy.py."""
    from tests.invitation_harness import InvitationJourney, InvitationSignInHarness

    return InvitationSignInHarness(InvitationJourney())
