from html import unescape
from urllib.parse import urlsplit

import pytest
from fakes import FakeCollection

from survey.auth.participants import generate_participants, sign_in_link, utc_now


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


def sign_in(client, participant_id, access_code):
    return client.post(
        "/sign-in",
        data={"participant_id": participant_id, "access_code": access_code},
    )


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
    with client.session_transaction() as session:
        assert "participant_id" not in session


def test_correct_code_signs_in_and_redirects(client, participants, participant):
    response = sign_in(client, participant.participant_id, participant.access_code)

    assert response.status_code == 302
    assert response.headers["Location"] == "/"
    with client.session_transaction() as session:
        assert session["participant_id"] == participant.participant_id


def test_wrong_code_is_rejected(client, participants, participant):
    response = sign_in(client, participant.participant_id, "AAAA-AAAA-AAAA-AAAA")

    assert response.status_code == 400
    page = response.get_data(as_text=True)
    assert "not correct" in page
    assert "AAAA-AAAA-AAAA-AAAA" not in page  # the wrong code is not shown back
    with client.session_transaction() as session:
        assert "participant_id" not in session


def test_unknown_id_is_rejected(client, participants, participant):
    response = sign_in(client, "ZZZZ-ZZZZ-ZZZZ", participant.access_code)
    assert response.status_code == 400


def test_missing_fields_are_rejected(client, participants):
    response = sign_in(client, "", "")

    assert response.status_code == 400
    assert "Enter your participant ID and access code" in response.get_data(
        as_text=True
    )


def test_completed_participant_cannot_sign_in_again(client, participants, participant):
    participants.docs[0]["survey_completed"] = True

    response = sign_in(client, participant.participant_id, participant.access_code)

    assert response.status_code == 403
    assert "already completed" in response.get_data(as_text=True)
    with client.session_transaction() as session:
        assert "participant_id" not in session
