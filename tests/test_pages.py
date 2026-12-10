from survey.models import Participant, create_participants, db


def make_participant(app, status=None) -> tuple[str, str]:
    """Create a participant. Returns (participant ID, access code)."""
    with app.app_context():
        participant_id, code = create_participants(1)[0]
        if status:
            db.session.get(Participant, participant_id).status = status
            db.session.commit()
    return participant_id, code


def signed_in_as(client):
    with client.session_transaction() as session:
        return session.get("participant_id")


def test_home_page_goes_to_sign_in(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.location == "/sign-in"


def test_sign_in_page_uses_the_ons_layout(client):
    response = client.get("/sign-in")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Sign in to the ONS Well-being Survey" in page
    assert "12-character access code" in page
    assert 'class="ons-header' in page
    assert 'class="ons-footer' in page


def test_a_valid_code_signs_the_participant_in(app, client):
    participant_id, code = make_participant(app)

    response = client.post("/sign-in", data={"access-code": code})

    assert response.location == "/survey/"
    assert signed_in_as(client) == participant_id


def test_a_code_is_accepted_in_lower_case_and_with_spaces(app, client):
    participant_id, code = make_participant(app)
    typed = code.lower().replace("-", " ")

    client.post("/sign-in", data={"access-code": typed})

    assert signed_in_as(client) == participant_id


def test_an_empty_code_shows_an_error(client):
    response = client.post("/sign-in", data={"access-code": "  "})

    assert response.status_code == 400
    assert "Enter an access code" in response.get_data(as_text=True)
    assert signed_in_as(client) is None


def test_a_wrong_code_shows_an_error(app, client):
    make_participant(app)

    response = client.post("/sign-in", data={"access-code": "AAAA-BBBB-CCCC"})

    assert response.status_code == 400
    assert "Access code not recognised" in response.get_data(as_text=True)
    assert signed_in_as(client) is None


def test_a_revoked_code_is_not_recognised(app, client):
    _, code = make_participant(app, status="revoked")

    response = client.post("/sign-in", data={"access-code": code})

    assert response.status_code == 400
    assert "Access code not recognised" in response.get_data(as_text=True)
    assert signed_in_as(client) is None


def test_a_finished_participant_who_signs_in_again_sees_already_completed(app, client):
    _, code = make_participant(app, status="completed")

    client.post("/sign-in", data={"access-code": code})

    assert client.get("/survey/").location == "/survey/complete"
    assert "You have already completed this survey" in client.get(
        "/survey/complete"
    ).get_data(as_text=True)


def test_signing_in_and_answering_the_whole_survey(app, client):
    participant_id, code = make_participant(app)

    client.post("/sign-in", data={"access-code": code})
    for number, score in enumerate((7, 8, 6, 2), start=1):
        client.post(f"/survey/question/{number}", data={"score": str(score)})
    response = client.post("/survey/check-answers")

    assert response.location == "/survey/complete"
    with app.app_context():
        participant = db.session.get(Participant, participant_id)
        assert (participant.q1, participant.q2, participant.q3, participant.q4) == (
            7,
            8,
            6,
            2,
        )
        assert participant.status == "completed"
