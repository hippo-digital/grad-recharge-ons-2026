import re
from html import unescape
from urllib.parse import urlsplit

import pytest
from conftest import FakeStore
from fakes import FakeCollection
from journey_doubles import InMemoryDraftStore
from pymongo.errors import ServerSelectionTimeoutError

from survey import create_app
from survey.auth.identity import SessionParticipantIdentity
from survey.auth.participants import generate_participants, sign_in_link, utc_now
from survey.survey_state import SurveyStateService

SECRET_KEY = "test-secret-key-that-is-at-least-32-characters"
SURVEY_ID = "fictional-survey"


@pytest.fixture
def participant():
    [p] = generate_participants(1)
    return p


@pytest.fixture
def participants(monkeypatch, participant):
    collection = FakeCollection([participant.to_record("wave-1", utc_now())])
    monkeypatch.setattr(
        "survey.auth.routes.participants_collection", lambda: collection
    )
    return collection


@pytest.fixture
def store():
    return FakeStore()


@pytest.fixture
def drafts():
    return InMemoryDraftStore()


@pytest.fixture
def app(store, drafts):
    # The sign-in page and the questionnaire together, with in-memory storage.
    return create_app(
        {"TESTING": True, "SECRET_KEY": SECRET_KEY, "SURVEY_ID": SURVEY_ID},
        survey_service=SurveyStateService(store),
        draft_store=drafts,
    )


def form_token(client, path="/sign-in"):
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def sign_in(client, participant_id, access_code, token=None):
    return client.post(
        "/sign-in",
        data={
            "participant_id": participant_id,
            "access_code": access_code,
            "csrf_token": token if token is not None else form_token(client),
        },
    )


def signed_in_id(client):
    with client.session_transaction() as session:
        return session.get("participant_id")


# The sign-in page


def test_sign_in_page_uses_ons_layout(client):
    response = client.get("/sign-in")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Participant ID" in page and "Access code" in page
    assert 'class="ons-header' in page
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"


def test_sign_in_link_fills_in_the_form_but_does_not_sign_in(client, participant):
    link = sign_in_link(
        "http://localhost", participant.participant_id, participant.access_code
    )
    url = urlsplit(link)

    page = unescape(client.get(f"{url.path}?{url.query}").get_data(as_text=True))

    assert f'value="{participant.participant_id}"' in page
    assert f'value="{participant.access_code}"' in page
    assert signed_in_id(client) is None


# Signing in


def test_correct_code_signs_in_and_goes_to_the_first_question(
    client, participants, participant
):
    response = sign_in(client, participant.participant_id, participant.access_code)

    assert response.status_code == 302
    assert response.headers["Location"] == "/questions/1"
    assert signed_in_id(client) == participant.participant_id


def test_wrong_code_is_rejected(client, participants, participant):
    response = sign_in(client, participant.participant_id, "AAAA-AAAA-AAAA-AAAA")

    assert response.status_code == 400
    page = response.get_data(as_text=True)
    assert "not correct" in page
    assert "AAAA-AAAA-AAAA-AAAA" not in page  # the wrong code is not shown back
    assert signed_in_id(client) is None


def test_unknown_id_is_rejected(client, participants, participant):
    response = sign_in(client, "ZZZZ-ZZZZ-ZZZZ", participant.access_code)
    assert response.status_code == 400
    assert signed_in_id(client) is None


def test_missing_fields_are_rejected(client, participants):
    response = sign_in(client, "", "")

    assert response.status_code == 400
    assert "Enter your participant ID and access code" in response.get_data(
        as_text=True
    )


def test_form_without_token_is_rejected(client, participants, participant):
    response = sign_in(
        client, participant.participant_id, participant.access_code, token=""
    )
    assert response.status_code == 400
    assert signed_in_id(client) is None


def test_sign_in_clears_the_previous_session(client, participants, participant):
    with client.session_transaction() as session:
        session["left_over"] = "from before"

    sign_in(client, participant.participant_id, participant.access_code)

    with client.session_transaction() as session:
        assert "left_over" not in session


def test_database_failure_shows_service_unavailable(client, monkeypatch, participant):
    def unavailable():
        raise ServerSelectionTimeoutError("no servers")

    monkeypatch.setattr("survey.auth.routes.participants_collection", unavailable)

    response = sign_in(client, participant.participant_id, participant.access_code)

    assert response.status_code == 503
    assert signed_in_id(client) is None


@pytest.mark.parametrize("secret_key", [None, "too-short"])
def test_sign_in_unavailable_without_a_proper_secret_key(secret_key):
    app = create_app({"TESTING": True, "SECRET_KEY": secret_key})

    assert app.test_client().get("/sign-in").status_code == 503


# Signing in, then the questionnaire


def test_signed_in_participant_can_answer_and_submit(
    client, participants, participant, store
):
    sign_in(client, participant.participant_id, participant.access_code)

    for number in range(1, 5):
        token = form_token(client, f"/questions/{number}")
        response = client.post(
            f"/questions/{number}", data={"answer": "7", "csrf_token": token}
        )
        assert response.status_code == 302

    token = form_token(client, "/check-answers")
    response = client.post("/check-answers", data={"csrf_token": token})

    assert response.headers["Location"] == "/confirmation"
    assert (SURVEY_ID, participant.participant_id) in store.submissions


def test_questions_need_sign_in(client):
    response = client.get("/questions/1")

    assert response.status_code == 401
    assert "/sign-in" in response.get_data(as_text=True)


def test_completed_participant_sees_already_completed(
    client, participants, participant, store
):
    store.submissions[(SURVEY_ID, participant.participant_id)] = {}

    sign_in(client, participant.participant_id, participant.access_code)
    response = client.get("/questions/1")

    assert "already" in response.get_data(as_text=True).lower()


def test_session_identity_ignores_non_text_values(app):
    with app.test_request_context():
        from flask import session

        session["participant_id"] = 123
        assert SessionParticipantIdentity().current_participant_id() is None
