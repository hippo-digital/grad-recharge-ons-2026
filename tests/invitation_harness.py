"""The complete access-code sign-in journey with in-memory services. Tests only.

Participants, access codes, Argon2id hashes and sign-in links come from
Isaac's code (survey/auth/participants.py, 6e200cf). The participants
collection is in memory; no MongoDB, no email, no names or addresses.
"""

import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from survey import create_app
from survey.auth.participants import new_participant, sign_in_link, utc_now
from survey.invitations import MemoryParticipants, ParticipantCollectionVerifier
from survey.mongo_drafts import MemoryDraftStore
from survey.questions import QUESTIONS
from survey.server_sessions import (
    MemorySessionStore,
    ServerSessionIdentity,
    fixed_store,
)
from survey.survey_state import SurveyStateService
from tests.conftest import FakeStore

SURVEY_ID = "fictional-survey"
BASE_URL = "https://survey.example.test"
QUESTION_KEYS = tuple(question["key"] for question in QUESTIONS)
SAMPLE = {"life_satisfaction": 7, "worthwhile": 8, "happiness": 6, "anxiety": 3}
FORM_TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')
FIELD = 'name="{}"[^>]*value="([^"]*)"'


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **delta):
        self.now += timedelta(**delta)


def form_token(response) -> str:
    match = FORM_TOKEN.search(response.get_data(as_text=True))
    assert match, "the page has no form token"
    return match.group(1)


def code_from_link(link: str) -> str:
    return parse_qs(urlsplit(link).query)["access_code"][0]


def field_value(response, name) -> str:
    match = re.search(FIELD.format(name), response.get_data(as_text=True))
    return match.group(1) if match else ""


class InvitationJourney:
    def __init__(self, **config):
        self.clock = Clock()
        accounts = [new_participant(f"TEST-PART-{n}") for n in ("AAAA", "BBBB")]
        self.participant_a, self.participant_b = (a.participant_id for a in accounts)
        self.access_codes = {a.participant_id: a.access_code for a in accounts}
        self.participants = MemoryParticipants(
            a.to_record("fictional", utc_now()) for a in accounts
        )
        self.invitations = ParticipantCollectionVerifier.in_memory(
            self.participants, clock=self.clock
        )
        self.links = {
            a.participant_id: sign_in_link(BASE_URL, a.participant_id, a.access_code)
            for a in accounts
        }
        self.sessions = MemorySessionStore()
        self.identity = ServerSessionIdentity(
            fixed_store(self.sessions), clock=self.clock
        )
        self.drafts = MemoryDraftStore(QUESTION_KEYS, clock=self.clock)
        self.store = FakeStore()
        settings = {
            "TESTING": True,
            "SECRET_KEY": secrets.token_hex(32),
            "SURVEY_ID": SURVEY_ID,
        }
        settings.update(config)
        self.app = create_app(
            settings,
            survey_service=SurveyStateService(self.store),
            draft_store=self.drafts,
            identity=self.identity,
            invitation_verifier=self.invitations,
        )

    def client(self):
        return self.app.test_client()

    def link(self, participant_id=None) -> str:
        return self.links[participant_id or self.participant_a]

    def open_link(self, client, link):
        parts = urlsplit(link)
        return client.get(f"{parts.path}?{parts.query}")

    def continue_sign_in(self, client, link):
        """Open the sign-in link, then submit the filled-in form."""
        page = self.open_link(client, link)
        assert page.status_code == 200, page.status_code
        return client.post(
            "/sign-in",
            data={
                "csrf_token": form_token(page),
                "participant_id": field_value(page, "participant_id"),
                "access_code": field_value(page, "access_code"),
            },
        )

    def type_sign_in(self, client, participant_id, access_code):
        page = client.get("/sign-in")
        return client.post(
            "/sign-in",
            data={
                "csrf_token": form_token(page),
                "participant_id": participant_id,
                "access_code": access_code,
            },
        )

    def sign_in(self, client, participant_id=None):
        response = self.continue_sign_in(client, self.link(participant_id))
        assert response.status_code == 303, response.status_code
        return response

    def answer(self, client, number, value):
        url = f"/questions/{number}"
        data = {"csrf_token": form_token(client.get(url)), "answer": value}
        return client.post(url, data=data)

    def answer_all(self, client, answers=SAMPLE):
        for number, key in enumerate(QUESTION_KEYS, start=1):
            assert self.answer(client, number, answers[key]).status_code == 302

    def submit(self, client):
        token = form_token(client.get("/check-answers"))
        return client.post("/check-answers", data={"csrf_token": token})

    def sign_out(self, client):
        token = form_token(client.get("/sign-out"))
        return client.post("/sign-out", data={"csrf_token": token})


class InvitationSignInHarness:
    """The "sign_in_harness" that tests/test_log_privacy.py asks for."""

    def __init__(self, journey: InvitationJourney):
        self.journey = journey
        self.app = journey.app

    @property
    def sign_in_url(self) -> str:
        """The page a sign-in link opens, with the access code in the query."""
        parts = urlsplit(self.journey.link(self.journey.participant_b))
        return f"{parts.path}?{parts.query}"

    def attempt_invalid_sign_in(self, client):
        """The right participant ID with a wrong access code."""
        return self.journey.type_sign_in(
            client, self.journey.participant_a, "WRNG-CODE-WRNG-CODE"
        )

    def attempt_valid_sign_in(self, client):
        return self.journey.sign_in(client)

    def secrets(self, *clients) -> list[str]:
        """Every value that must never be logged."""
        values = [self.journey.participant_a, self.journey.participant_b]
        values += list(self.journey.access_codes.values())
        values += [r["access_code_hash"] for r in self.journey.participants.records]
        values += list(self.journey.sessions.records)
        for client in clients:
            with client.session_transaction() as browser_session:
                values += [
                    value
                    for value in browser_session.values()
                    if isinstance(value, str)
                ]
        return values
