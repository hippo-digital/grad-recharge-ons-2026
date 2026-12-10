"""The complete participant journey with access-code sign-in.

In-memory services and fictional participants (tests/invitation_harness.py).
No MongoDB and no email. The MongoDB session and draft adapters are tested
against mocks in tests/test_mongo_sessions_drafts.py, and against a real
database only by the pending tests in tests/test_mongo_auth_integration.py.

Stakeholder clarification, 10 December 2026: sign-in details are
pre-generated, reusable and valid for two weeks; the application never asks
for an email address; each participant submits once. Participant IDs, access
codes, Argon2id hashes and links come from Isaac's code (6e200cf); two-week
expiry is being added by Isaac, so only the session cap for a record that
carries expires_at is tested here.
"""

import logging
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import urlsplit

import pytest

from survey.auth.participants import sign_in_link
from survey.invitations import INVITATION_VALIDITY, InvitationGrant
from survey.mongo_drafts import DRAFT_RETENTION
from survey.server_sessions import SESSION_KEY, hash_reference
from survey.survey_state import SurveyOutcome
from tests.invitation_harness import (
    BASE_URL,
    SAMPLE,
    SURVEY_ID,
    InvitationJourney,
    form_token,
    code_from_link,
    field_value,
)
from tests.test_status_pages import normalise, parse


@pytest.fixture
def journey():
    return InvitationJourney()


def text(response):
    return normalise(response.get_data(as_text=True))


def browser_reference(client):
    with client.session_transaction() as browser_session:
        return browser_session.get(SESSION_KEY)


# 1. Isaac's reusable access codes mapped to existing participant IDs


def test_sign_in_link_signs_in_its_existing_participant(journey):
    client = journey.client()

    journey.sign_in(client, journey.participant_b)
    journey.answer_all(client)
    journey.submit(client)

    assert set(journey.store.submissions) == {(SURVEY_ID, journey.participant_b)}


def test_access_code_can_be_used_again(journey):
    first, second, third = journey.client(), journey.client(), journey.client()

    for client in (first, second, third):
        journey.sign_in(client)
        assert client.get("/questions/1").status_code == 200

    references = {browser_reference(c) for c in (first, second, third)}
    assert len(references) == 3  # one separate session per sign-in
    assert len(journey.sessions.records) == 3


def test_only_the_argon2id_hash_is_stored(journey):
    code = journey.access_codes[journey.participant_a]
    [record] = [
        r
        for r in journey.participants.records
        if r["participant_id"] == journey.participant_a
    ]

    assert record["access_code_hash"].startswith("$argon2id$")
    assert code not in str(journey.participants.records)
    assert "email" not in str(journey.participants.records)


def test_link_format_is_isaacs():
    link = sign_in_link(BASE_URL + "/", "K7QM-4XRP-9TBD", "8YES-SZEJ-V7M9-4YSE")

    assert link == (
        f"{BASE_URL}/sign-in?participant_id=K7QM-4XRP-9TBD"
        "&access_code=8YES-SZEJ-V7M9-4YSE"
    )


def test_typed_details_are_normalised(journey):
    code = journey.access_codes[journey.participant_a]
    typed_id = journey.participant_a.lower().replace("-", " ")

    response = journey.type_sign_in(
        journey.client(), typed_id, code.lower().replace("-", "")
    )

    assert response.status_code == 303


@pytest.mark.parametrize(
    ("participant_id", "access_code"),
    [("", "x"), ("x", ""), ("   ", "   ")],
)
def test_missing_details_are_refused_without_storage(
    journey, participant_id, access_code
):
    journey.participants.fail = True  # storage must not be consulted

    response = journey.type_sign_in(journey.client(), participant_id, access_code)

    assert response.status_code == 400
    assert "Enter your participant ID and access code." in text(response)


@pytest.mark.parametrize("which", ["wrong code", "unknown id", "too long"])
def test_wrong_details_are_refused_generically(journey, which):
    code = journey.access_codes[journey.participant_a]
    participant_id, access_code = {
        "wrong code": (journey.participant_a, "WRNG-CODE-WRNG-CODE"),
        "unknown id": ("ZZZZ-ZZZZ-ZZZZ", code),
        "too long": (journey.participant_a, code + "X" * 100),
    }[which]
    client = journey.client()

    response = journey.type_sign_in(client, participant_id, access_code)

    assert response.status_code == 400
    assert "The participant ID or access code is not correct." in text(response)
    assert code not in response.get_data(as_text=True)  # never echoed
    assert browser_reference(client) is None


def test_opening_the_link_fills_in_the_form_but_does_not_sign_in(journey):
    client = journey.client()

    page = journey.open_link(client, journey.link())

    assert page.status_code == 200
    assert field_value(page, "participant_id") == journey.participant_a
    assert field_value(page, "access_code") == code_from_link(journey.link())
    assert browser_reference(client) is None
    assert journey.sessions.records == {}
    assert client.get("/questions/1").status_code == 401


def test_sign_in_needs_the_form_token(journey):
    client = journey.client()
    journey.open_link(client, journey.link())

    response = client.post(
        "/sign-in",
        data={
            "participant_id": journey.participant_a,
            "access_code": journey.access_codes[journey.participant_a],
        },
    )

    assert response.status_code == 400
    assert journey.sessions.records == {}


def test_completed_flag_is_not_what_locks_out(journey):
    """Isaac's route refuses sign-in when survey_completed is set. Here the
    transactional submission record decides, on every questionnaire page."""
    for record in journey.participants.records:
        record["survey_completed"] = True
    client = journey.client()

    journey.sign_in(client)

    assert client.get("/questions/1").status_code == 200  # nothing submitted


# 2 and 3. Expiry (being added by Isaac) caps the session


def set_expiry(journey, expires_at):
    for record in journey.participants.records:
        record["expires_at"] = expires_at


def test_records_without_expiry_still_sign_in(journey):
    assert all("expires_at" not in r for r in journey.participants.records)
    journey.clock.advance(days=30)

    journey.sign_in(journey.client())


def test_expired_record_is_refused(journey):
    set_expiry(journey, journey.clock.now + timedelta(days=14))
    journey.clock.advance(days=14, seconds=-1)
    journey.sign_in(journey.client())

    journey.clock.advance(seconds=1)
    expired = journey.continue_sign_in(journey.client(), journey.link())

    assert expired.status_code == 400
    assert "not correct" in text(expired)


def test_naive_expiry_from_mongodb_is_read_as_utc(journey):
    set_expiry(journey, (journey.clock.now - timedelta(seconds=1)).replace(tzinfo=None))

    assert journey.continue_sign_in(journey.client(), journey.link()).status_code == 400


def test_session_never_outlives_its_invitation(journey):
    set_expiry(journey, journey.clock.now + timedelta(minutes=10))
    client = journey.client()
    journey.sign_in(client)

    journey.clock.advance(minutes=9)
    assert client.get("/questions/1").status_code == 200
    journey.clock.advance(minutes=1)
    assert client.get("/questions/1").status_code == 401


def test_session_cap_is_refused_if_already_past(journey):
    with journey.app.test_request_context("/"):
        with pytest.raises(ValueError):
            journey.identity.start_session(
                journey.participant_a, not_after=journey.clock.now
            )
    assert journey.sessions.records == {}


def test_invitation_expiring_during_sign_in_is_refused(journey):
    class ExpiresNow:
        def verify(self, participant_id, access_code):
            return InvitationGrant(journey.participant_a, journey.clock.now)

    journey.app.extensions["invitation_verifier"] = lambda: ExpiresNow()

    response = journey.continue_sign_in(journey.client(), journey.link())

    assert response.status_code == 400
    assert journey.sessions.records == {}


def test_sign_out_ends_the_session_but_not_the_access_code(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.sign_out(client)
    assert client.get("/questions/1").status_code == 401

    journey.sign_in(client)
    assert client.get("/questions/1").status_code == 200


# 4. Drafts across separate browser sessions, and concurrent access


def test_drafts_follow_the_participant_to_another_device(journey):
    laptop, phone = journey.client(), journey.client()
    journey.sign_in(laptop)
    journey.answer(laptop, 1, 4)
    journey.answer(laptop, 2, 9)

    journey.sign_in(phone)  # laptop still signed in

    assert phone.get("/questions/4").headers["Location"] == "/questions/3"
    page = phone.get("/questions/2").get_data(as_text=True)
    [checked] = re.findall(r"<input[^>]*\bchecked\b[^>]*>", page)
    assert 'value="9"' in checked
    journey.answer(phone, 3, 5)
    assert laptop.get("/questions/4").status_code == 200


def test_concurrent_sessions_answering_keep_every_answer(journey):
    laptop, phone = journey.client(), journey.client()
    journey.sign_in(laptop)
    journey.sign_in(phone)

    journey.answer(laptop, 1, 7)
    journey.answer(phone, 2, 8)
    journey.answer(laptop, 3, 6)
    journey.answer(phone, 3, 2)  # the later save of one question wins

    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == {
        "life_satisfaction": 7,
        "worthwhile": 8,
        "happiness": 2,
    }


# 5. One final submission, whichever device submits


def test_second_device_cannot_submit_again(journey):
    laptop, phone = journey.client(), journey.client()
    journey.sign_in(laptop)
    journey.sign_in(phone)
    journey.answer_all(laptop)
    phone_token = form_token(phone.get("/check-answers"))

    assert journey.submit(laptop).headers["Location"] == "/confirmation"
    again = phone.post("/check-answers", data={"csrf_token": phone_token})

    assert "Already completed" in text(again)
    assert journey.store.submissions == {(SURVEY_ID, journey.participant_a): SAMPLE}
    assert "Already completed" in text(phone.get("/questions/1"))


def test_simultaneous_submissions_from_two_devices_store_once(journey):
    clients = [journey.client(), journey.client()]
    for client in clients:
        journey.sign_in(client)
    journey.answer_all(clients[0])
    tokens = [form_token(client.get("/check-answers")) for client in clients]
    barrier = threading.Barrier(2)

    def submit(index):
        barrier.wait()
        return clients[index].post("/check-answers", data={"csrf_token": tokens[index]})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, range(2)))

    confirmations = [
        r for r in responses if r.headers.get("Location") == "/confirmation"
    ]
    assert len(confirmations) == 1
    assert journey.store.submissions == {(SURVEY_ID, journey.participant_a): SAMPLE}


def test_reusing_the_invitation_after_submission_shows_completed(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer_all(client)
    journey.submit(client)

    returning = journey.client()
    journey.sign_in(returning)

    assert "Already completed" in text(returning.get("/questions/1"))
    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == {}


# 6. No email collection


def test_sign_in_page_asks_only_for_id_and_code(journey):
    page = journey.client().get("/sign-in")

    body = page.get_data(as_text=True)
    assert page.status_code == 200
    assert set(re.findall(r'<input[^>]*name="([^"]+)"', body)) == {
        "csrf_token",
        "participant_id",
        "access_code",
    }
    assert 'type="email"' not in body


@pytest.mark.parametrize("url", ["/", "/sign-in", "/privacy-notice", "/cookies"])
def test_no_page_has_an_email_field(journey, url):
    assert 'type="email"' not in journey.client().get(url).get_data(as_text=True)


# 4 and 5. The participant's existing unique ID, session and protected pages


def test_sign_in_uses_the_existing_participant_id(journey):
    client = journey.client()

    response = journey.sign_in(client)

    assert response.headers["Location"] == "/"
    journey.answer_all(client)
    assert journey.submit(client).headers["Location"] == "/confirmation"
    assert journey.store.submissions == {(SURVEY_ID, journey.participant_a): SAMPLE}


def test_browser_holds_only_a_random_reference(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer(client, 1, 7)

    with client.session_transaction() as browser_session:
        stored = dict(browser_session)
    assert set(stored) == {SESSION_KEY, "_csrf_token"}
    reference = stored[SESSION_KEY]
    assert journey.participant_a not in str(stored)
    assert "7" not in str(stored).replace(reference, "").replace(
        stored["_csrf_token"], ""
    )
    assert list(journey.sessions.records) == [hash_reference(reference)]
    assert reference not in str(journey.sessions.records)


def test_signed_cookie_with_participant_id_is_not_enough(journey):
    """Farah's original session held only participant_id in the cookie."""
    client = journey.client()
    with client.session_transaction() as browser_session:
        browser_session["participant_id"] = journey.participant_a
        browser_session[SESSION_KEY] = secrets.token_urlsafe(32)

    assert client.get("/questions/1").status_code == 401


def test_sign_in_replaces_any_earlier_session(journey):
    """A reference planted before sign-in is never used after it."""
    client = journey.client()
    planted = secrets.token_urlsafe(32)
    with client.session_transaction() as browser_session:
        browser_session[SESSION_KEY] = planted

    journey.sign_in(client)

    assert browser_reference(client) != planted


def test_signed_in_participant_sees_the_questionnaire_and_sign_out(journey):
    client = journey.client()
    journey.sign_in(client)

    home = client.get("/")
    question = client.get("/questions/1")

    assert "Start the survey" in text(home)
    assert question.status_code == 200
    assert "data-sign-out-link" in question.get_data(as_text=True)


# 6. Unauthenticated access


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
def test_unauthenticated_access_is_refused(journey, method, url):
    response = getattr(journey.client(), method)(url, data={"answer": "5"})

    assert response.status_code == 401
    assert journey.drafts.drafts == {}


def test_signed_out_homepage_offers_sign_in(journey):
    page = text(journey.client().get("/"))

    assert "open the sign-in link in your invitation" in page
    assert "Sign out" not in page


# 7. Session expiry, revocation and replay


def test_idle_session_expires(journey):
    client = journey.client()
    journey.sign_in(client)

    journey.clock.advance(minutes=29)
    assert client.get("/questions/1").status_code == 200
    journey.clock.advance(minutes=29)  # activity moved the idle expiry
    assert client.get("/questions/1").status_code == 200
    journey.clock.advance(minutes=31)
    assert client.get("/questions/1").status_code == 401


def test_session_expires_after_its_absolute_lifetime(journey):
    client = journey.client()
    journey.sign_in(client)

    for _ in range(4):
        journey.clock.advance(minutes=29)
        assert client.get("/questions/1").status_code == 200
    journey.clock.advance(minutes=5)  # 2 hours 1 minute after sign-in

    assert client.get("/questions/1").status_code == 401


def test_sign_out_revokes_the_server_session_and_refuses_replay(journey):
    client = journey.client()
    journey.sign_in(client)
    with client.session_transaction() as browser_session:
        copied = dict(browser_session)

    response = journey.sign_out(client)

    assert response.status_code == 303
    assert journey.sessions.records == {}
    assert client.get("/questions/1").status_code == 401
    attacker = journey.client()
    with attacker.session_transaction() as browser_session:
        browser_session.update(copied)
    assert attacker.get("/questions/1").status_code == 401


def test_sign_out_when_session_storage_fails_is_not_confirmed(journey):
    # The preserved sign-out contract: when the identity provider cannot be
    # consulted, sign-out shows Service temporarily unavailable, never
    # "You have signed out".
    client = journey.client()
    journey.sign_in(client)
    token = form_token(client.get("/sign-out"))
    journey.sessions.fail = True

    response = client.post("/sign-out", data={"csrf_token": token})

    assert response.status_code == 503
    assert "You have signed out" not in text(response)
    journey.sessions.fail = False
    assert journey.sign_out(client).status_code == 303
    assert journey.sessions.records == {}


def test_failed_revocation_is_never_confirmed(journey):
    class DeleteFails(type(journey.sessions)):
        def delete(self, reference_hash):
            raise ConnectionError("Simulated failure quoting " + reference_hash)

    journey.sessions.__class__ = DeleteFails
    client = journey.client()
    journey.sign_in(client)

    response = journey.sign_out(client)

    assert response.status_code == 503
    assert "Sign-out could not be completed" in text(response)
    assert browser_reference(client) is None


def test_session_storage_failure_fails_closed(journey, caplog):
    client = journey.client()
    journey.sign_in(client)
    journey.sessions.fail = True

    assert client.get("/questions/1").status_code == 503
    assert client.get("/").status_code == 200  # public page still works
    assert journey.participant_a not in caplog.text


def test_session_cannot_be_started_when_storage_fails(journey):
    client = journey.client()
    journey.sessions.fail = True

    response = journey.continue_sign_in(client, journey.link())

    assert response.status_code == 503
    assert browser_reference(client) is None


# 8. Drafts kept and isolated


def test_drafts_survive_sign_out_and_a_new_sign_in(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer(client, 1, 4)
    journey.answer(client, 2, 9)
    journey.sign_out(client)

    returning = journey.client()
    journey.sign_in(returning)

    assert returning.get("/questions/4").headers["Location"] == "/questions/3"
    page = returning.get("/questions/2").get_data(as_text=True)
    [checked] = re.findall(r"<input[^>]*\bchecked\b[^>]*>", page)
    assert 'value="9"' in checked


def test_drafts_are_isolated_between_participants(journey):
    a, b = journey.client(), journey.client()
    journey.sign_in(a)
    journey.sign_in(b, journey.participant_b)

    journey.answer(a, 1, 2)
    journey.answer(b, 1, 9)

    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == {
        "life_satisfaction": 2
    }
    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_b) == {
        "life_satisfaction": 9
    }
    assert b.get("/questions/2").status_code == 200
    assert a.get("/questions/2").status_code == 200


def test_drafts_last_for_the_whole_invitation_validity(journey):
    assert DRAFT_RETENTION >= INVITATION_VALIDITY
    client = journey.client()
    journey.sign_in(client)
    journey.answer(client, 1, 4)
    journey.clock.advance(days=14)  # the end of a two-week invitation

    returning = journey.client()
    journey.sign_in(returning)
    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == {
        "life_satisfaction": 4
    }


def test_drafts_expire_after_the_provisional_retention(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer(client, 1, 4)
    journey.clock.advance(seconds=DRAFT_RETENTION.total_seconds() + 1)

    returning = journey.client()
    journey.sign_in(returning)
    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == {}


# 9 to 13. Navigation, submission, lockout, closure


def test_complete_questionnaire_navigation_and_review(journey):
    client = journey.client()
    journey.sign_in(client)

    assert client.get("/questions/3").headers["Location"] == "/questions/1"
    journey.answer_all(client)
    review = client.get("/check-answers")
    assert review.status_code == 200
    for value in SAMPLE.values():
        assert f">{value}<" in review.get_data(as_text=True).replace(" ", "")
    change = journey.answer(client, 2, 1)
    assert change.headers["Location"] == "/questions/3"


def test_duplicate_submission_and_modification_are_refused(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer_all(client)
    assert journey.submit(client).headers["Location"] == "/confirmation"
    assert "submitted" in text(client.get("/confirmation")).lower()

    token = form_token(client.get("/sign-out"))
    for url in ("/questions/1", "/check-answers"):
        again = client.post(url, data={"csrf_token": token, "answer": "0"})
        assert "Already completed" in text(again)
    assert journey.store.submissions[(SURVEY_ID, journey.participant_a)] == SAMPLE
    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == {}


def test_returning_completed_participant_is_locked_out(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer_all(client)
    journey.submit(client)
    journey.sign_out(client)

    returning = journey.client()
    journey.sign_in(returning)

    assert "Already completed" in text(returning.get("/questions/1"))


def test_closure_and_reopening(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer_all(client)
    journey.store.open = False

    assert client.get("/questions/1").status_code == 403
    token = form_token(client.get("/sign-out"))
    closed = client.post("/check-answers", data={"csrf_token": token})
    assert closed.status_code == 403
    assert "Survey closed" in text(closed)
    assert journey.store.submissions == {}

    journey.store.open = True
    assert journey.submit(client).headers["Location"] == "/confirmation"


def test_completed_takes_precedence_over_closed(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.answer_all(client)
    journey.submit(client)
    journey.store.open = False

    assert "Already completed" in text(client.get("/questions/1"))


# 14. Storage failures


def test_participant_storage_failure_fails_closed(journey, caplog):
    client = journey.client()
    journey.participants.fail = True

    response = journey.continue_sign_in(client, journey.link())

    assert response.status_code == 503
    assert "Service temporarily unavailable" in text(response)
    assert "Could not check a sign-in (InvitationStorageError" in caplog.text
    assert client.get("/questions/1").status_code == 401


def test_broken_verifier_provider_fails_closed(journey, caplog):
    def broken():
        raise ConnectionError("mongodb://user:secret@host")  # pragma: allowlist secret

    journey.app.extensions["invitation_verifier"] = broken

    response = journey.continue_sign_in(journey.client(), journey.link())

    assert response.status_code == 503
    assert "secret@host" not in caplog.text


def test_draft_storage_failure_keeps_the_session(journey):
    client = journey.client()
    journey.sign_in(client)
    journey.drafts.fail = True

    assert client.get("/questions/1").status_code == 503
    journey.drafts.fail = False
    assert client.get("/questions/1").status_code == 200


def test_unknown_submission_outcome_keeps_drafts(journey):
    class UnknownOutcome(type(journey.store)):
        def submit_final_answers(self, *args):
            from survey.survey_state import SurveyStorageError

            raise SurveyStorageError("Simulated unknown commit outcome")

    journey.store.__class__ = UnknownOutcome
    client = journey.client()
    journey.sign_in(client)
    journey.answer_all(client)

    response = journey.submit(client)

    assert response.status_code == 503
    assert "Do not assume they were saved" in text(response)
    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == SAMPLE


def test_sign_in_without_configured_services_fails_closed():
    from survey import create_app

    app = create_app({"TESTING": True, "SECRET_KEY": secrets.token_hex(32)})
    client = app.test_client()

    assert client.get("/sign-in").status_code == 503
    assert client.post("/sign-in", data={}).status_code in (400, 503)


def test_sign_in_without_a_verifier_fails_closed(journey, caplog):
    del journey.app.extensions["invitation_verifier"]

    response = journey.continue_sign_in(journey.client(), journey.link())

    assert response.status_code == 503
    assert "no participant verifier is configured" in caplog.text


def test_sign_in_without_a_secret_key_fails_closed(journey):
    journey.app.config["SECRET_KEY"] = None

    opened = journey.open_link(journey.client(), journey.link())
    posted = journey.client().post("/sign-in", data={})

    assert opened.status_code == 503
    assert posted.status_code in (400, 503)


# 15. Public pages during the journey


@pytest.mark.parametrize(
    "url", ["/accessibility-statement", "/privacy-notice", "/cookies"]
)
def test_statutory_pages_keep_session_and_drafts(journey, url):
    client = journey.client()
    journey.sign_in(client)
    journey.answer(client, 1, 6)
    before = dict(journey.sessions.records)
    with client.session_transaction() as browser_session:
        cookie_before = dict(browser_session)

    page = client.get(url)

    assert page.status_code == 200
    with client.session_transaction() as browser_session:
        assert dict(browser_session) == cookie_before
    assert set(journey.sessions.records) == set(before)
    assert journey.drafts.get_answers(SURVEY_ID, journey.participant_a) == {
        "life_satisfaction": 6
    }
    assert client.get("/questions/2").status_code == 200


@pytest.mark.parametrize(
    "url", ["/accessibility-statement", "/privacy-notice", "/cookies", "/sign-in"]
)
def test_public_pages_work_when_session_storage_is_down(journey, url):
    journey.sessions.fail = True

    assert journey.client().get(url).status_code == 200


# 16. Privacy-sensitive logging and URL leakage


def test_full_journey_logs_no_identifiers_tokens_or_answers(journey, caplog):
    client = journey.client()
    with caplog.at_level(logging.DEBUG):
        journey.sign_in(client)
        journey.answer_all(client)
        journey.submit(client)
        journey.sign_out(client)

    sensitive = [
        journey.participant_a,
        *journey.access_codes.values(),
        *(r["access_code_hash"] for r in journey.participants.records),
    ]
    for value in sensitive:
        assert value not in caplog.text


def test_sign_in_pages_are_not_cached_and_send_no_referrer(journey):
    client = journey.client()
    link = journey.link()
    responses = [
        client.get("/sign-in"),
        journey.open_link(client, link),
        journey.continue_sign_in(client, link),
        journey.type_sign_in(client, "x", "y"),
    ]

    for response in responses:
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["Referrer-Policy"] == "no-referrer"


def test_after_sign_in_the_address_bar_no_longer_holds_the_code(journey):
    response = journey.sign_in(journey.client())

    assert response.status_code == 303
    assert urlsplit(response.headers["Location"]).query == ""


# 17. Structural accessibility of the new pages


@pytest.mark.parametrize(
    ("step", "heading"),
    [
        ("sign_in", "Sign in to the survey"),
        ("link", "Sign in to the survey"),
        ("error", "Sign in to the survey"),
        ("welcome", "Wellbeing survey"),
    ],
)
def test_sign_in_page_structure(journey, step, heading):
    client = journey.client()
    if step == "sign_in":
        response = client.get("/sign-in")
    elif step == "link":
        response = journey.open_link(client, journey.link())
    elif step == "welcome":
        response = client.get("/")
    else:
        response = journey.type_sign_in(client, journey.participant_a, "wrong")

    structure = parse(response.get_data(as_text=True))
    assert structure.html_lang == "en"
    assert normalise(structure.title) == f"{heading} - ONS Well-being Survey"
    assert structure.main_count == 1
    assert structure.skip_link_targets == ["#main-content"]
    # The ONS error panel's title (h2) comes before the h1 when there is an
    # error; otherwise the h1 comes first.
    first = 1 if step == "error" else 0
    assert structure.headings_in_main[first] == ("h1", heading)
    assert [h for h, _ in structure.headings_in_main].count("h1") == 1
    assert structure.images_without_alt == []


def test_new_pages_have_one_sign_out_control_when_signed_in(journey):
    client = journey.client()
    journey.sign_in(client)

    for url in ("/sign-in", "/"):
        page = client.get(url).get_data(as_text=True)
        assert page.count("data-sign-out-link") == 1


def test_survey_outcome_enum_unchanged():
    # The submission contract the routes rely on is preserved.
    assert {outcome.value for outcome in SurveyOutcome} == {
        "eligible",
        "completed",
        "closed",
        "submitted",
        "storage_failure",
    }
