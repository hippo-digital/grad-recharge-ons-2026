"""Signing out: the control on every signed-in page, and ending the session.

The real sign-in is not implemented yet. These tests use SessionBoundIdentity
from tests/journey_doubles.py, which models the contract the real identity
provider must meet (a server-side session record that sign-out revokes).
Fictional participants only; no database is used.
"""

import logging
import re
import secrets
from types import SimpleNamespace

import pytest

from survey import create_app
from survey.participant_identity import SessionRevocationError
from survey.survey_state import SurveyStateService
from tests.conftest import FakeStore
from tests.journey_doubles import (
    PARTICIPANT_A,
    PARTICIPANT_B,
    SURVEY_ID,
    InMemoryDraftStore,
    SessionBoundIdentity,
)
from tests.test_status_pages import normalise, parse

TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')
HEADER_SIGN_OUT = re.compile(
    r'<a[^>]*href="/sign-out"[^>]*>(?:(?!</a>).)*Sign out', re.S
)
SAMPLE = {"life_satisfaction": 7, "worthwhile": 8, "happiness": 6, "anxiety": 3}


@pytest.fixture
def journey():
    return SimpleNamespace(
        store=FakeStore(), drafts=InMemoryDraftStore(), identity=SessionBoundIdentity()
    )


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
def app(journey):
    return make_app(journey)


@pytest.fixture
def participant(app, journey):
    client = app.test_client()
    journey.identity.sign_in_for_test(client, PARTICIPANT_A)
    return client


def token_from(response):
    match = TOKEN.search(response.get_data(as_text=True))
    assert match, "the page has no form token"
    return match.group(1)


def answer_all(client):
    for number, key in enumerate(SAMPLE, start=1):
        url = f"/questions/{number}"
        data = {"csrf_token": token_from(client.get(url)), "answer": SAMPLE[key]}
        assert client.post(url, data=data).status_code == 302


def submit(client):
    token = token_from(client.get("/check-answers"))
    return client.post("/check-answers", data={"csrf_token": token})


def sign_out(client):
    return client.post(
        "/sign-out", data={"csrf_token": token_from(client.get("/sign-out"))}
    )


def has_sign_out_control(response):
    page = response.get_data(as_text=True)
    return bool(HEADER_SIGN_OUT.search(page)) and "data-sign-out-link" in page


# The sign-out control


def test_sign_out_control_on_every_signed_in_page(journey, participant):
    pages = [participant.get("/questions/1")]
    answer_all(participant)
    pages.append(participant.get("/check-answers"))
    submit(participant)
    pages += [participant.get("/confirmation"), participant.get("/questions/1")]
    assert "Already completed" in normalise(pages[-1].get_data(as_text=True))

    for response in pages:
        assert has_sign_out_control(response), response.request.path


def test_sign_out_control_when_the_survey_is_closed(journey, participant):
    journey.store.open = False

    response = participant.get("/questions/1")

    assert response.status_code == 403
    assert has_sign_out_control(response)


def test_no_sign_out_control_without_a_signed_in_participant(app):
    client = app.test_client()
    for url in ("/", "/questions/1", "/signed-out"):
        response = client.get(url)
        assert not has_sign_out_control(response), url
        assert "/sign-out" not in response.get_data(as_text=True), url


def test_sign_out_link_leads_to_a_confirmation_page(journey, participant):
    response = participant.get("/sign-out")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    structure = parse(response.get_data(as_text=True))
    assert normalise(structure.title) == "Sign out - ONS Well-being Survey"
    assert structure.headings_in_main == [("h1", "Sign out")]
    assert structure.controls.count("form") == 1
    assert 'method="post"' in response.get_data(as_text=True)
    # Visiting the page does not sign out.
    assert participant.get("/questions/1").status_code == 200
    assert journey.identity.active


# Ending the session


def test_sign_out_ends_the_session(journey, participant):
    answer_all(participant)

    response = sign_out(participant)

    assert response.status_code == 303
    assert response.headers["Location"] == "/signed-out"
    assert response.headers["Clear-Site-Data"] == '"cache"'
    assert response.headers["Cache-Control"] == "no-store"
    assert journey.identity.active == {}
    # Only the one-time "signed out" flag is left: no session reference and
    # no form token. Showing the confirmation removes the cookie entirely.
    app = participant.application
    cookie = participant.get_cookie("session").value
    data = app.session_interface.get_signing_serializer(app).loads(cookie)
    assert data == {"_signed_out": True}
    participant.get("/signed-out")
    assert participant.get_cookie("session") is None
    for url in ("/questions/1", "/check-answers", "/confirmation", "/sign-out"):
        refused = participant.get(url)
        assert refused.status_code == 401, url
        assert "Sign in required" in normalise(refused.get_data(as_text=True))
        assert not has_sign_out_control(refused)


def test_signed_out_page(participant):
    response = participant.get(sign_out(participant).headers["Location"])

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    structure = parse(response.get_data(as_text=True))
    assert normalise(structure.title) == "You have signed out - ONS Well-being Survey"
    assert structure.headings_in_main == [("h1", "You have signed out")]
    assert structure.controls == []


def test_replayed_old_cookie_is_refused(app, journey, participant):
    participant.get("/questions/1")
    old_cookie = participant.get_cookie("session").value

    sign_out(participant)
    attacker = app.test_client()
    attacker.set_cookie("session", old_cookie)

    assert attacker.get("/questions/1").status_code == 401
    assert attacker.get("/check-answers").status_code == 401


def test_old_form_token_is_refused_after_signing_in_again(journey, participant):
    old_token = token_from(participant.get("/questions/1"))
    sign_out(participant)
    journey.identity.sign_in_for_test(participant, PARTICIPANT_A)

    response = participant.post(
        "/questions/1", data={"csrf_token": old_token, "answer": "5"}
    )

    assert response.status_code == 400
    assert journey.drafts.drafts == {}


@pytest.mark.parametrize("token", [None, "", "not-the-token"])
def test_sign_out_needs_the_form_token(journey, participant, token):
    participant.get("/sign-out")
    data = {} if token is None else {"csrf_token": token}

    response = participant.post("/sign-out", data=data)

    assert response.status_code == 400
    assert journey.identity.active
    assert participant.get("/questions/1").status_code == 200


def test_sign_out_is_isolated_between_participants(app, journey, participant):
    other = app.test_client()
    journey.identity.sign_in_for_test(other, PARTICIPANT_B)

    sign_out(participant)

    assert participant.get("/questions/1").status_code == 401
    assert other.get("/questions/1").status_code == 200


def test_drafts_are_kept_until_retention_is_agreed(journey, participant):
    # Provisional: draft deletion and expiry need team agreement (README).
    answer_all(participant)
    sign_out(participant)
    journey.identity.sign_in_for_test(participant, PARTICIPANT_A)

    assert journey.drafts.drafts[(SURVEY_ID, PARTICIPANT_A)] == SAMPLE
    assert submit(participant).headers["Location"] == "/confirmation"


def test_get_sign_out_when_not_signed_in(app):
    response = app.test_client().get("/sign-out")

    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"


def test_sign_out_without_a_usable_secret_key(journey):
    client = make_app(journey, SECRET_KEY=None).test_client()

    assert client.get("/sign-out").status_code == 503
    assert client.post("/sign-out").status_code == 503


def test_default_identity_signs_nobody_in_and_sign_out_is_safe(monkeypatch):
    for name in ("FLASK_SECRET_KEY", "SURVEY_ID", "MONGODB_URI"):
        monkeypatch.delenv(name, raising=False)
    app = create_app({"SECRET_KEY": secrets.token_hex(32)})
    client = app.test_client()

    assert client.get("/sign-out").status_code == 401
    with client.session_transaction() as test_session:
        test_session["_csrf_token"] = "fictional-form-token"
    response = client.post("/sign-out", data={"csrf_token": "fictional-form-token"})
    assert response.status_code == 401
    assert client.get("/signed-out").headers["Location"] == "/"


def test_every_page_sends_no_referrer(app, participant):
    for response in (
        app.test_client().get("/"),
        participant.get("/questions/1"),
        participant.get("/sign-out"),
        app.test_client().get("/signed-out"),
    ):
        assert response.headers["Referrer-Policy"] == "no-referrer"


# Sign out on the homepage and service-unavailable pages


def test_sign_out_control_on_the_homepage(participant):
    assert has_sign_out_control(participant.get("/"))


@pytest.mark.parametrize(
    "missing",
    [{"SURVEY_ID": None}, {"draft_store": None}, {"survey_service": None}],
)
def test_sign_out_without_survey_or_draft_storage(journey, missing):
    config = {"TESTING": True, "SECRET_KEY": secrets.token_hex(32)}
    config["SURVEY_ID"] = SURVEY_ID
    services = {
        "survey_service": SurveyStateService(journey.store),
        "draft_store": journey.drafts,
    }
    if "SURVEY_ID" in missing:
        config["SURVEY_ID"] = None
    else:
        services.update(missing)
    app = create_app(config, identity=journey.identity, **services)
    client = app.test_client()
    journey.identity.sign_in_for_test(client, PARTICIPANT_A)

    unavailable = client.get("/questions/1")
    assert unavailable.status_code == 503
    assert has_sign_out_control(unavailable)

    assert sign_out(client).headers["Location"] == "/signed-out"
    assert journey.identity.active == {}


# Failed revocation


class RevocationFails(SessionBoundIdentity):
    """The session store cannot be reached when signing out."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def end_session(self):
        raise self.error


@pytest.mark.parametrize(
    "error_type", [SessionRevocationError, ConnectionError, RuntimeError]
)
def test_failed_revocation_is_never_confirmed(journey, error_type, caplog):
    leaked = f"{PARTICIPANT_A} session-ref-{secrets.token_hex(4)}"
    journey.identity = RevocationFails(error_type(leaked))
    app = make_app(journey)
    client = app.test_client()
    journey.identity.sign_in_for_test(client, PARTICIPANT_A)

    with caplog.at_level(logging.DEBUG):
        response = sign_out(client)

    assert response.status_code == 503
    page = normalise(response.get_data(as_text=True))
    assert "Sign-out could not be completed" in page
    assert "could not confirm that your session has ended" in page
    assert "You have signed out" not in page
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Clear-Site-Data"] == '"cache"'
    # This browser no longer holds the session cookie or form token.
    assert client.get_cookie("session") is None
    # Going to the signed-out page afterwards does not confirm anything.
    follow_up = client.get("/signed-out")
    assert follow_up.status_code == 302
    assert "You have signed out" not in follow_up.get_data(as_text=True)
    # The log names the failure without the exception's message.
    assert f"Could not revoke the session on sign-out ({error_type.__name__})" in (
        caplog.text
    )
    assert PARTICIPANT_A not in caplog.text
    assert "session-ref-" not in caplog.text


def test_failed_revocation_page_structure(journey):
    journey.identity = RevocationFails(SessionRevocationError())
    client = make_app(journey).test_client()
    journey.identity.sign_in_for_test(client, PARTICIPANT_A)

    structure = parse(sign_out(client).get_data(as_text=True))

    assert structure.headings_in_main == [("h1", "Sign-out could not be completed")]
    assert structure.controls == []


def test_signed_out_page_needs_a_successful_sign_out(app, participant):
    for client in (app.test_client(), participant):
        response = client.get("/signed-out")
        assert response.status_code == 302
        assert response.headers["Location"] == "/"

    confirmed = participant.get(sign_out(participant).headers["Location"])
    assert confirmed.status_code == 200
    # The confirmation is shown once.
    assert participant.get("/signed-out").status_code == 302


def test_failing_identity_check_does_not_break_public_pages(journey, caplog):
    class Broken(SessionBoundIdentity):
        def current_participant_id(self):
            raise ConnectionError(f"{PARTICIPANT_A} unreachable")

    journey.identity = Broken()
    client = make_app(journey).test_client()

    with caplog.at_level(logging.ERROR):
        response = client.get("/")

    assert response.status_code == 200
    assert not has_sign_out_control(response)
    assert "(ConnectionError)" in caplog.text
    assert PARTICIPANT_A not in caplog.text


# Identity provider failures and unauthenticated sign-out


class IdentityFails(SessionBoundIdentity):
    """The identity provider itself raises, quoting sensitive values."""

    def __init__(self, error_type):
        super().__init__()
        self.error = error_type(f"{PARTICIPANT_A} session-ref-{secrets.token_hex(4)}")

    def current_participant_id(self):
        raise self.error


@pytest.mark.parametrize("error_type", [ConnectionError, RuntimeError, KeyError])
@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/questions/1"),
        ("post", "/questions/1"),
        ("get", "/check-answers"),
        ("post", "/check-answers"),
        ("get", "/confirmation"),
        ("get", "/sign-out"),
        ("post", "/sign-out"),
        ("get", "/"),
    ],
)
def test_identity_provider_failure_is_handled_without_leaks(
    journey, caplog, error_type, method, url
):
    journey.identity = IdentityFails(error_type)
    # Flask's real error handling, so an unhandled exception would be logged.
    app = make_app(journey, PROPAGATE_EXCEPTIONS=False)
    client = app.test_client()

    with caplog.at_level(logging.DEBUG):
        response = getattr(client, method)(url, data={"answer": "5"})

    if url == "/":
        assert response.status_code == 200
        assert not has_sign_out_control(response)
    else:
        assert response.status_code == 503
        page = normalise(response.get_data(as_text=True))
        assert "Service temporarily unavailable" in page
        assert "You have signed out" not in page
        assert response.headers["Cache-Control"] == "no-store"
    assert f"Identity provider failed ({error_type.__name__})" in caplog.text
    assert PARTICIPANT_A not in caplog.text
    assert "session-ref-" not in caplog.text
    assert "Traceback" not in caplog.text
    assert "Exception on" not in caplog.text  # Flask's unhandled-error log
    assert journey.store.submissions == {}
    assert journey.drafts.drafts == {}


def test_unauthenticated_post_never_confirms_sign_out(app, participant, journey):
    # A browser with a valid form token but no signed-in participant: for
    # example, the server-side session already expired or was revoked.
    token = token_from(participant.get("/questions/1"))
    journey.identity.active.clear()

    response = participant.post("/sign-out", data={"csrf_token": token})

    assert response.status_code == 401
    assert "You have signed out" not in normalise(response.get_data(as_text=True))
    assert "Clear-Site-Data" not in response.headers
    assert participant.get_cookie("session") is None
    assert participant.get("/signed-out").headers["Location"] == "/"


# Browser findings: one Sign out control, and spacing on the confirmation page


def test_footer_has_no_duplicate_sign_out(participant):
    page = participant.get("/questions/1").get_data(as_text=True)
    footer = re.search(r"<footer.*?</footer>", page, re.S).group(0)

    assert "/sign-out" not in footer
    assert "ons-footer__button-container" not in footer
    assert "Open Government Licence" in footer  # the rest of the footer stays
    # The header button (larger screens) and the link above the content
    # (small screens) are the only two, and CSS shows one at a time.
    assert page.count('href="/sign-out"') == 2
    assert 'class="ons-u-d-no@m' in page


def test_sign_out_button_and_return_link_are_spaced(participant):
    page = participant.get("/sign-out").get_data(as_text=True)

    assert re.search(
        r'<form method="post" action="/sign-out" class="ons-u-mb-l">', page
    )
