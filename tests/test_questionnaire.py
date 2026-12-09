"""The participant journey: questionnaire pages connected to the survey state.

Uses in-memory doubles and fictional participants only; no database is used.
"""

import logging
import re
import secrets
from types import SimpleNamespace

import pytest

import survey.journey
from survey import create_app
from survey.drafts import DraftStorageError
from survey.questions import QUESTIONS
from survey.survey_state import SurveyOutcome, SurveyStateService, SurveyStorageError
from tests.conftest import FakeStore
from tests.journey_doubles import (
    PARTICIPANT_A,
    PARTICIPANT_B,
    SURVEY_ID,
    FixedIdentity,
    InMemoryDraftStore,
)

KEYS = ("life_satisfaction", "worthwhile", "happiness", "anxiety")
SAMPLE = {"life_satisfaction": 7, "worthwhile": 8, "happiness": 6, "anxiety": 3}
TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')


def make_app(journey, **config):
    settings = {"TESTING": True, "SECRET_KEY": secrets.token_hex(32)}
    settings["SURVEY_ID"] = SURVEY_ID
    settings.update(config)
    return create_app(
        settings,
        survey_service=SurveyStateService(journey.store),
        draft_store=journey.drafts,
        identity=journey.identity,
    )


@pytest.fixture
def journey(fake_store):
    return SimpleNamespace(
        store=fake_store, drafts=InMemoryDraftStore(), identity=FixedIdentity()
    )


@pytest.fixture
def journey_app(journey):
    return make_app(journey)


@pytest.fixture
def participant(journey_app):
    return journey_app.test_client()


def token_from(response):
    match = TOKEN.search(response.get_data(as_text=True))
    assert match, "the page has no form token"
    return match.group(1)


def answer(client, number, value, *, change=False):
    url = f"/questions/{number}" + ("?change=1" if change else "")
    data = {"csrf_token": token_from(client.get(url))}
    if value is not None:
        data["answer"] = value
    return client.post(url, data=data)


def answer_all(client, answers=SAMPLE):
    for number, key in enumerate(KEYS, start=1):
        response = answer(client, number, str(answers[key]))
        assert response.status_code == 302
    return response


def submit(client):
    return client.post(
        "/check-answers", data={"csrf_token": token_from(client.get("/check-answers"))}
    )


def drafts_of(journey, participant_id=PARTICIPANT_A):
    return journey.drafts.drafts.get((SURVEY_ID, participant_id), {})


def text(response):
    return " ".join(response.get_data(as_text=True).split())


# Unauthenticated access


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/questions/1"),
        ("post", "/questions/1"),
        ("get", "/check-answers"),
        ("post", "/check-answers"),
        ("get", "/confirmation"),
    ],
)
def test_unauthenticated_participant_is_refused(journey, participant, method, url):
    journey.identity.participant_id = None

    response = getattr(participant, method)(url, data={"answer": "5"})

    assert response.status_code == 401
    assert "Sign in required" in text(response)
    assert response.headers["Cache-Control"] == "no-store"
    assert journey.drafts.drafts == {}
    assert journey.store.submissions == {}
    assert participant.get_cookie("session") is None


def test_empty_participant_id_counts_as_signed_out(journey, participant):
    journey.identity.participant_id = ""

    assert participant.get("/questions/1").status_code == 401


# Validation


@pytest.mark.parametrize(
    "value", [None, "", "11", "-1", "abc", "7.5", " 7", "07", "+7", "1e1", "٣"]
)
def test_missing_invalid_and_out_of_range_answers_are_refused(
    journey, participant, value
):
    response = answer(participant, 1, value)

    assert response.status_code == 400
    page = text(response)
    assert "<title>Error: " in page
    assert "There is a problem with your answer" in page
    assert "Select a number from 0 to 10" in page
    assert drafts_of(journey) == {}


@pytest.mark.parametrize("value", range(11))
def test_every_whole_number_from_0_to_10_is_accepted(journey, participant, value):
    response = answer(participant, 1, str(value))

    assert response.status_code == 302
    assert response.headers["Location"] == "/questions/2"
    assert drafts_of(journey) == {"life_satisfaction": value}


def test_question_page_keeps_wording_anchors_and_progress(participant):
    answer_all(participant)
    page = text(participant.get("/questions/4"))
    assert QUESTIONS[3]["text"] in page
    assert "0 – Not at all anxious" in page
    assert "10 – Completely anxious" in page
    assert "Question 4 of 4" in page
    assert "Save and continue" in page


# Navigation and editing


def test_later_questions_need_earlier_answers(participant):
    response = participant.get("/questions/3")

    assert response.status_code == 302
    assert response.headers["Location"] == "/questions/1"


def test_returning_to_a_question_shows_the_saved_answer(participant):
    answer(participant, 1, "4")
    answer(participant, 2, "9")

    page = participant.get("/questions/1").get_data(as_text=True)

    [checked] = re.findall(r"<input[^>]*\bchecked\b[^>]*>", page)
    assert 'value="4"' in checked
    assert 'href="/"' in page  # Previous goes to the start page from question 1
    assert 'href="/questions/1"' in participant.get("/questions/2").get_data(
        as_text=True
    )


def test_editing_a_previous_answer_continues_the_questionnaire(journey, participant):
    answer(participant, 1, "4")
    answer(participant, 2, "9")

    response = answer(participant, 1, "5")

    assert response.headers["Location"] == "/questions/2"
    assert drafts_of(journey) == {"life_satisfaction": 5, "worthwhile": 9}


def test_change_from_summary_returns_to_check_answers(journey, participant):
    answer_all(participant)

    response = answer(participant, 2, "1", change=True)

    assert response.headers["Location"] == "/check-answers"
    assert drafts_of(journey)["worthwhile"] == 1


def test_check_answers_needs_every_answer(participant):
    answer(participant, 1, "4")

    response = participant.get("/check-answers")

    assert response.headers["Location"] == "/questions/2"


def test_summary_shows_each_answer_with_its_question(participant):
    answer_all(participant)

    page = participant.get("/check-answers").get_data(as_text=True)

    positions = [page.index(question["text"]) for question in QUESTIONS]
    assert positions == sorted(positions)
    for number, (start, key) in enumerate(zip(positions, KEYS), start=1):
        end = positions[number] if number < len(positions) else len(page)
        section = page[start:end]
        assert re.search(rf">\s*{SAMPLE[key]}\s*<", section)
        assert f"/questions/{number}?change=1" in section
    assert "You cannot change your answers after you submit." in page


# Submission


def test_successful_submission(journey, participant):
    answer_all(participant)

    response = submit(participant)

    assert response.status_code == 302
    assert response.headers["Location"] == "/confirmation"
    assert journey.store.submissions == {(SURVEY_ID, PARTICIPANT_A): SAMPLE}
    assert drafts_of(journey) == {}
    confirmation = participant.get("/confirmation")
    assert confirmation.status_code == 200
    assert "Your answers have been submitted" in text(confirmation)
    assert confirmation.headers["Cache-Control"] == "no-store"


def test_only_saved_answers_are_submitted(journey, participant):
    answer_all(participant)
    token = token_from(participant.get("/check-answers"))

    participant.post(
        "/check-answers", data={"csrf_token": token, "life_satisfaction": "0"}
    )

    assert journey.store.submissions[(SURVEY_ID, PARTICIPANT_A)] == SAMPLE


def test_duplicate_submission_shows_already_completed(journey, participant):
    answer_all(participant)
    token = token_from(participant.get("/check-answers"))
    participant.post("/check-answers", data={"csrf_token": token})

    response = participant.post("/check-answers", data={"csrf_token": token})

    assert response.status_code == 200
    assert "Already completed" in text(response)
    assert journey.store.submissions == {(SURVEY_ID, PARTICIPANT_A): SAMPLE}


def test_completed_answers_cannot_be_changed(journey, participant):
    answer_all(participant)
    token = token_from(participant.get("/questions/1"))
    submit(participant)

    for response in (
        participant.get("/questions/1"),
        participant.post("/questions/1", data={"csrf_token": token, "answer": "0"}),
        participant.get("/check-answers"),
    ):
        assert response.status_code == 200
        assert "Already completed" in text(response)
    assert drafts_of(journey) == {}
    assert journey.store.submissions[(SURVEY_ID, PARTICIPANT_A)] == SAMPLE


class CompletedElsewhereStore(FakeStore):
    """Another request submitted between the status check and this submission."""

    def submit_final_answers(self, survey_id, participant_id, answers):
        return SurveyOutcome.COMPLETED


def test_concurrent_duplicate_shows_already_completed(journey, participant):
    journey.store = CompletedElsewhereStore()
    participant = make_app(journey).test_client()
    answer_all(participant)

    response = submit(participant)

    assert response.status_code == 200
    assert "Already completed" in text(response)


# Survey closure


def test_closure_during_the_questionnaire(journey, participant):
    answer(participant, 1, "4")
    token = token_from(participant.get("/questions/2"))
    journey.store.open = False

    for response in (
        participant.get("/questions/2"),
        participant.post("/questions/2", data={"csrf_token": token, "answer": "5"}),
    ):
        assert response.status_code == 403
        assert "Survey closed" in text(response)
    assert drafts_of(journey) == {"life_satisfaction": 4}


def test_closure_before_final_submission_then_reopening(journey, participant):
    answer_all(participant)
    token = token_from(participant.get("/check-answers"))
    journey.store.open = False

    response = participant.post("/check-answers", data={"csrf_token": token})

    assert response.status_code == 403
    assert "Survey closed" in text(response)
    assert journey.store.submissions == {}
    assert drafts_of(journey) == SAMPLE

    journey.store.open = True
    assert submit(participant).headers["Location"] == "/confirmation"


class ClosedAtSubmissionStore(FakeStore):
    """The survey closes between the status check and the atomic submission."""

    def submit_final_answers(self, survey_id, participant_id, answers):
        return SurveyOutcome.CLOSED


def test_closure_racing_with_submission(journey):
    journey.store = ClosedAtSubmissionStore()
    participant = make_app(journey).test_client()
    answer_all(participant)

    response = submit(participant)

    assert response.status_code == 403
    assert "Survey closed" in text(response)
    assert drafts_of(journey) == SAMPLE


# Storage failures


class FailingSubmissionStore(FakeStore):
    def submit_final_answers(self, survey_id, participant_id, answers):
        raise SurveyStorageError("Simulated commit outcome unknown")


def test_storage_failure_on_submission_never_confirms(journey):
    journey.store = FailingSubmissionStore()
    participant = make_app(journey).test_client()
    answer_all(participant)

    response = submit(participant)

    assert response.status_code == 503
    page = text(response)
    assert "Service temporarily unavailable" in page
    assert "could not confirm" in page
    assert "have been submitted" not in page
    assert response.headers["Cache-Control"] == "no-store"
    assert drafts_of(journey) == SAMPLE
    assert participant.get("/confirmation").headers["Location"] == "/check-answers"


class FailingStatusStore(FakeStore):
    def is_completed(self, survey_id, participant_id):
        raise SurveyStorageError("Simulated read failure")


def test_storage_failure_reading_status(journey):
    journey.store = FailingStatusStore()
    participant = make_app(journey).test_client()

    for url in ("/questions/1", "/check-answers", "/confirmation"):
        response = participant.get(url)
        assert response.status_code == 503
        assert "Service temporarily unavailable" in text(response)


def test_draft_storage_failure(journey, participant):
    answer(participant, 1, "4")
    token = token_from(participant.get("/questions/2"))
    journey.drafts.fail = True

    response = participant.post(
        "/questions/2", data={"csrf_token": token, "answer": "5"}
    )

    assert response.status_code == 503
    assert "Service temporarily unavailable" in text(response)


# Confirmation page


def test_confirmation_needs_a_submission(participant):
    assert participant.get("/confirmation").headers["Location"] == "/check-answers"
    answer_all(participant)
    assert participant.get("/confirmation").headers["Location"] == "/check-answers"


def test_confirmation_when_closed_without_submission(journey, participant):
    journey.store.open = False

    response = participant.get("/confirmation")

    assert response.status_code == 403
    assert "have been submitted" not in text(response)


# Isolation between participants


def test_participants_are_isolated(journey, participant):
    answer(participant, 1, "4")
    answer(participant, 2, "9")

    journey.identity.participant_id = PARTICIPANT_B
    assert participant.get("/questions/2").headers["Location"] == "/questions/1"
    assert "checked" not in participant.get("/questions/1").get_data(as_text=True)
    other = {"life_satisfaction": 1, "worthwhile": 2, "happiness": 3, "anxiety": 4}
    answer_all(participant, other)
    submit(participant)

    journey.identity.participant_id = PARTICIPANT_A
    assert drafts_of(journey) == {"life_satisfaction": 4, "worthwhile": 9}
    assert participant.get("/confirmation").headers["Location"] == "/check-answers"
    answer(participant, 3, "6")
    answer(participant, 4, "3")
    submit(participant)

    assert journey.store.submissions == {
        (SURVEY_ID, PARTICIPANT_B): other,
        (SURVEY_ID, PARTICIPANT_A): {**SAMPLE, "life_satisfaction": 4, "worthwhile": 9},
    }


# Cookies and form tokens


def test_session_cookie_holds_only_the_form_token(journey_app, participant):
    answer_all(participant)
    response = submit(participant)
    assert response.status_code == 302

    raw = participant.get_cookie("session").value
    data = journey_app.session_interface.get_signing_serializer(journey_app).loads(raw)
    assert set(data) == {"_csrf_token"}
    for secret in (PARTICIPANT_A, *KEYS):
        assert secret not in raw


def test_session_cookie_flags(participant):
    response = participant.get("/questions/1")

    [set_cookie] = response.headers.getlist("Set-Cookie")
    assert "Secure" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie


@pytest.mark.parametrize("token", [None, "", "not-the-token"])
def test_answer_needs_the_form_token(journey, participant, token):
    participant.get("/questions/1")
    data = {"answer": "5"} if token is None else {"answer": "5", "csrf_token": token}

    response = participant.post("/questions/1", data=data)

    assert response.status_code == 400
    assert drafts_of(journey) == {}


def test_submission_needs_the_form_token(journey, participant):
    answer_all(participant)

    response = participant.post("/check-answers", data={})

    assert response.status_code == 400
    assert journey.store.submissions == {}


def test_form_token_is_not_shared_between_browsers(journey, journey_app):
    first, second = journey_app.test_client(), journey_app.test_client()
    token = token_from(first.get("/questions/1"))
    second.get("/questions/1")

    response = second.post("/questions/1", data={"csrf_token": token, "answer": "5"})

    assert response.status_code == 400


# No authentication bypass or unsafe fallback outside test mode


@pytest.mark.parametrize(
    "injected",
    [
        {"identity": FixedIdentity()},
        {"draft_store": InMemoryDraftStore()},
        {"survey_service": SurveyStateService(FakeStore())},
    ],
)
def test_test_doubles_are_refused_outside_test_mode(injected):
    with pytest.raises(RuntimeError, match="TESTING"):
        create_app(**injected)


class ProductionLikeStore:
    """Not marked test_only, to exercise the app as it runs outside tests."""

    def is_open(self, survey_id):
        return True

    def is_completed(self, survey_id, participant_id):
        return False

    def submit_final_answers(self, survey_id, participant_id, answers):
        return SurveyOutcome.SUBMITTED


class ProductionLikeDrafts:
    def get_answers(self, survey_id, participant_id):
        return {}

    def save_answer(self, survey_id, participant_id, key, value):
        raise AssertionError("no participant should reach this")

    def clear(self, survey_id, participant_id):
        raise AssertionError("no participant should reach this")


@pytest.fixture
def no_mongodb(monkeypatch):
    def refuse():
        raise AssertionError("the test must not connect to MongoDB")

    monkeypatch.setattr(survey.journey, "create_mongo_store_from_env", refuse)
    for name in ("FLASK_SECRET_KEY", "SURVEY_ID", "MONGODB_URI", "MONGODB_DATABASE"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/questions/1"),
        ("post", "/questions/1"),
        ("get", "/check-answers"),
        ("post", "/check-answers"),
        ("get", "/confirmation"),
    ],
)
def test_without_authentication_production_fails_closed(no_mongodb, method, url):
    app = create_app(
        {"SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": SURVEY_ID},
        survey_service=SurveyStateService(ProductionLikeStore()),
        draft_store=ProductionLikeDrafts(),
    )

    response = getattr(app.test_client(), method)(url, data={"answer": "5"})

    assert response.status_code == 401


def test_missing_production_configuration_fails_safely(no_mongodb):
    app = create_app()

    for url in ("/questions/1", "/check-answers", "/confirmation"):
        response = app.test_client().get(url)
        assert response.status_code == 503
        assert "Service temporarily unavailable" in text(response)
    assert app.test_client().get("/").status_code == 200


def test_unavailable_mongodb_fails_safely(monkeypatch, no_mongodb):
    def unavailable():
        raise SurveyStorageError("Simulated missing configuration")

    monkeypatch.setattr(survey.journey, "create_mongo_store_from_env", unavailable)
    identity = ProductionLikeIdentity()
    identity.participant_id = PARTICIPANT_A
    app = create_app(
        {"SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": SURVEY_ID},
        draft_store=ProductionLikeDrafts(),
        identity=identity,
    )

    assert app.test_client().get("/questions/1").status_code == 503


def test_tests_never_connect_to_mongodb_by_default(no_mongodb, journey):
    app = create_app(
        {"TESTING": True, "SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": SURVEY_ID},
        draft_store=journey.drafts,
        identity=journey.identity,
    )

    assert app.test_client().get("/questions/1").status_code == 503


SHORT_KEY = "k" * (survey.journey.MIN_SECRET_KEY_LENGTH - 1)


@pytest.mark.parametrize(
    "config", [{"SECRET_KEY": None}, {"SECRET_KEY": SHORT_KEY}, {"SURVEY_ID": ""}]
)
def test_missing_or_weak_configuration_is_unavailable(journey, config):
    client = make_app(journey, **config).test_client()

    assert client.get("/questions/1").status_code == 503


def test_no_sign_in_or_test_routes_are_registered(journey_app):
    # Update this list when the agreed sign-in routes are added.
    rules = {
        rule.rule
        for rule in journey_app.url_map.iter_rules()
        if rule.endpoint.startswith("survey.")
    }
    assert rules == {
        "/",
        "/questions/<int:number>",
        "/check-answers",
        "/confirmation",
        "/sign-out",
        "/signed-out",
        # Public statutory content pages (tests/test_statutory_pages.py).
        "/accessibility-statement",
        "/privacy-notice",
        "/cookies",
    }
    assert not any("sign-in" in rule or "login" in rule for rule in rules)


def test_secret_key_of_minimum_length_is_accepted(journey):
    key = secrets.token_hex(survey.journey.MIN_SECRET_KEY_LENGTH // 2)
    client = make_app(journey, SECRET_KEY=key).test_client()

    assert client.get("/questions/1").status_code == 200


@pytest.mark.parametrize("number", [0, 5])
def test_unknown_question_numbers_are_not_found(participant, number):
    assert participant.get(f"/questions/{number}").status_code == 404


class ClearFailsDraftStore(InMemoryDraftStore):
    def clear(self, survey_id, participant_id):
        raise DraftStorageError("Simulated failure after submission")


def test_submission_is_confirmed_even_if_the_draft_cannot_be_cleared(journey):
    journey.drafts = ClearFailsDraftStore()
    participant = make_app(journey).test_client()
    answer_all(participant)

    response = submit(participant)

    assert response.headers["Location"] == "/confirmation"
    assert journey.store.submissions == {(SURVEY_ID, PARTICIPANT_A): SAMPLE}
    assert "Already completed" in text(participant.get("/questions/1"))


class ProductionLikeIdentity:
    """Stands in for the agreed sign-in method; not marked test_only."""

    def __init__(self):
        self.participant_id = None

    def current_participant_id(self):
        return self.participant_id


def test_production_connects_only_after_sign_in_and_once(monkeypatch, no_mongodb):
    created = []

    def factory():
        store = ProductionLikeStore()
        store.close = lambda: None
        created.append(store)
        return store

    monkeypatch.setattr(survey.journey, "create_mongo_store_from_env", factory)
    monkeypatch.setattr(survey.journey.atexit, "register", lambda function: None)
    identity = ProductionLikeIdentity()
    app = create_app(
        {"SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": SURVEY_ID},
        draft_store=ProductionLikeDrafts(),
        identity=identity,
    )
    client = app.test_client()

    for method in ("get", "post"):
        for url in ("/questions/1", "/check-answers", "/confirmation"):
            assert getattr(client, method)(url).status_code in (401, 405)
    assert created == []

    identity.participant_id = PARTICIPANT_A
    for _ in range(2):
        assert client.get("/questions/1").status_code == 200
    assert len(created) == 1


# Caching and logging


def test_every_journey_response_is_not_cached(journey, participant):
    responses = [
        participant.get("/questions/3"),  # redirect
        answer(participant, 1, "abc"),  # validation error
        participant.post("/questions/1", data={"answer": "5"}),  # missing token
        participant.get("/questions/9"),  # not found
        participant.get("/confirmation"),  # redirect
    ]
    answer_all(participant)
    responses += [participant.get("/check-answers"), submit(participant)]
    responses += [participant.get("/confirmation"), participant.get("/questions/1")]
    journey.identity.participant_id = None
    responses.append(participant.get("/questions/1"))

    assert {response.status_code for response in responses} == {
        200,
        302,
        400,
        401,
        404,
    }
    for response in responses:
        assert response.headers["Cache-Control"] == "no-store", response.status

    assert "Cache-Control" not in participant.get("/").headers


SENSITIVE = (
    PARTICIPANT_A,
    "life_satisfaction",
    "mongodb+srv://app-user:<fictional-app-password>@app.example.invalid/",
)


class DriverError(Exception):
    """Stands in for a driver error that quotes stored values."""


def leaky_failure(message):
    try:
        raise DriverError(" ".join(SENSITIVE))
    except DriverError as cause:
        raise SurveyStorageError(message) from cause


class LeakyStore(FakeStore):
    def is_completed(self, survey_id, participant_id):
        if self.fail_status:
            leaky_failure("Could not read participant completion")
        return super().is_completed(survey_id, participant_id)

    def submit_final_answers(self, survey_id, participant_id, answers):
        leaky_failure("Could not determine whether the submission committed")


class LeakyDrafts(InMemoryDraftStore):
    def _check(self):
        if self.fail:
            try:
                raise DriverError(" ".join(SENSITIVE))
            except DriverError as cause:
                raise DraftStorageError("Could not read drafts") from cause


def test_logs_name_errors_without_identifiers_answers_or_credentials(journey, caplog):
    journey.store, journey.drafts = LeakyStore(), LeakyDrafts()
    journey.store.fail_status = False
    participant = make_app(journey).test_client()
    answer_all(participant)

    with caplog.at_level(logging.DEBUG):
        assert submit(participant).status_code == 503
        journey.store.fail_status = True
        assert participant.get("/questions/1").status_code == 503
        journey.drafts.fail = True
        journey.store.fail_status = False
        assert participant.get("/questions/1").status_code == 503

    assert "SurveyStorageError <- DriverError" in caplog.text
    assert "DraftStorageError <- DriverError" in caplog.text
    for value in (*SENSITIVE, "fictional-app-password"):
        assert value not in caplog.text
    assert "Traceback" not in caplog.text
