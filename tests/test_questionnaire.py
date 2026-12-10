import pytest

from survey import create_app
from survey.models import Participant, db


def sign_in(client) -> str:
    """Sign in a new participant with the development login. Returns their ID."""
    client.get("/dev/start")
    with client.session_transaction() as session:
        return session["participant_id"]


def answer(client, number, score, change=False):
    url = f"/survey/question/{number}" + ("?change=1" if change else "")
    return client.post(url, data={"score": str(score)})


def answer_all(client, scores=(7, 8, 6, 2)):
    for number, score in enumerate(scores, start=1):
        answer(client, number, score)


def saved(app, participant_id):
    """Read a participant straight from the database: ({question: score}, status)."""
    with app.app_context():
        participant = db.session.get(Participant, participant_id)
        scores = {n: getattr(participant, f"q{n}") for n in range(1, 5)}
        return scores, participant.status


NO_ANSWERS = {1: None, 2: None, 3: None, 4: None}


# Signing in


def test_survey_pages_need_a_signed_in_participant(client):
    for url in [
        "/survey/",
        "/survey/question/1",
        "/survey/check-answers",
        "/survey/complete",
    ]:
        response = client.get(url)
        assert response.status_code == 302
        assert response.location == "/sign-in"


def test_dev_login_is_off_unless_configured(tmp_path, monkeypatch):
    monkeypatch.delenv("FLASK_DEV_LOGIN", raising=False)
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///"
            + (tmp_path / "db.sqlite").as_posix(),
        }
    )
    assert app.test_client().get("/dev/start").status_code == 404


# The questions


def test_intro_page_links_to_the_first_question(client):
    sign_in(client)
    page = client.get("/survey/").get_data(as_text=True)
    assert "Start survey" in page

    response = client.get("/survey/continue")
    assert response.location == "/survey/question/1"


def test_question_page_uses_the_ons_layout_and_shows_a_0_to_10_scale(client):
    sign_in(client)
    page = client.get("/survey/question/1").get_data(as_text=True)

    assert "Overall, how satisfied are you with your life nowadays?" in page
    assert "Question 1 of 4" in page
    assert 'class="ons-header' in page
    assert page.count('type="radio"') == 11
    for score in range(11):
        assert f'value="{score}"' in page


def test_answering_moves_to_the_next_question(client):
    sign_in(client)
    response = answer(client, 1, 7)
    assert response.location == "/survey/question/2"


@pytest.mark.parametrize("score", [None, "", "11", "-1", "abc", "5.5", "²"])
def test_an_answer_from_0_to_10_is_required(client, app, score):
    participant_id = sign_in(client)
    data = {} if score is None else {"score": score}

    response = client.post("/survey/question/1", data=data)

    assert response.status_code == 400
    assert "Select a number from 0 to 10" in response.get_data(as_text=True)
    assert saved(app, participant_id) == (NO_ANSWERS, "not_started")


def test_a_participant_cannot_skip_a_question(client, app):
    participant_id = sign_in(client)
    answer(client, 1, 5)

    assert client.get("/survey/question/3").location == "/survey/question/2"
    assert answer(client, 4, 9).location == "/survey/question/2"
    assert client.get("/survey/check-answers").location == "/survey/question/2"
    assert saved(app, participant_id)[0] == {1: 5, 2: None, 3: None, 4: None}


def test_an_unknown_question_is_not_found(client):
    sign_in(client)
    assert client.get("/survey/question/5").status_code == 404


# Progress


def test_progress_is_saved_and_the_participant_resumes_where_they_left_off(app, client):
    participant_id = sign_in(client)
    answer(client, 1, 4)
    answer(client, 2, 6)

    # The participant comes back later, in a new browser session.
    returning = app.test_client()
    with returning.session_transaction() as session:
        session["participant_id"] = participant_id

    assert "Continue survey" in returning.get("/survey/").get_data(as_text=True)
    assert returning.get("/survey/continue").location == "/survey/question/3"
    # Their earlier answer is still selected.
    page = " ".join(returning.get("/survey/question/2").get_data(as_text=True).split())
    assert 'value="6" name="score" checked' in page
    assert 'value="5" name="score" checked' not in page


# Check answers


def test_check_answers_page_shows_every_answer(client):
    sign_in(client)
    answer_all(client, (7, 8, 6, 2))

    response = client.get("/survey/check-answers")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Check your answers" in page
    for text in ["satisfied", "worthwhile", "happy", "anxious"]:
        assert text in page
    for score in (7, 8, 6, 2):
        assert f'<span class="ons-summary__text">{score}</span>' in page


def test_last_question_goes_to_check_answers(client):
    sign_in(client)
    for number, score in enumerate((1, 2, 3), start=1):
        answer(client, number, score)
    assert answer(client, 4, 4).location == "/survey/check-answers"


def test_a_participant_can_change_an_answer_before_submitting(client, app):
    participant_id = sign_in(client)
    answer_all(client, (7, 8, 6, 2))

    response = answer(client, 2, 3, change=True)

    assert response.location == "/survey/check-answers"
    assert saved(app, participant_id) == ({1: 7, 2: 3, 3: 6, 4: 2}, "in_progress")


# Submitting


def test_submitting_saves_the_answers_and_shows_a_confirmation(client, app):
    participant_id = sign_in(client)
    answer_all(client, (7, 8, 6, 2))

    response = client.post("/survey/check-answers")
    assert response.location == "/survey/complete"

    page = client.get("/survey/complete").get_data(as_text=True)
    assert "your answers have been submitted" in page

    assert saved(app, participant_id) == ({1: 7, 2: 8, 3: 6, 4: 2}, "completed")


def test_only_a_random_id_and_scores_are_stored(client, app):
    participant_id = sign_in(client)
    answer_all(client)
    client.post("/survey/check-answers")

    assert len(participant_id) == 36
    columns = {column.name for column in Participant.__table__.columns}
    assert columns == {"id", "code_hash", "q1", "q2", "q3", "q4", "status"}


def test_a_revoked_participant_is_signed_out(client, app):
    participant_id = sign_in(client)
    with app.app_context():
        db.session.get(Participant, participant_id).status = "revoked"
        db.session.commit()

    assert client.get("/survey/question/1").location == "/sign-in"


def test_confirmation_page_needs_a_submitted_survey(client):
    sign_in(client)
    answer_all(client)
    assert client.get("/survey/complete").location == "/survey/check-answers"


def test_a_finished_participant_is_locked_out(client, app):
    participant_id = sign_in(client)
    answer_all(client, (7, 8, 6, 2))
    client.post("/survey/check-answers")

    for url in [
        "/survey/",
        "/survey/continue",
        "/survey/question/1",
        "/survey/check-answers",
    ]:
        assert client.get(url).location == "/survey/complete"

    assert answer(client, 1, 0).location == "/survey/complete"
    assert answer(client, 1, 0, change=True).location == "/survey/complete"
    assert client.post("/survey/check-answers").location == "/survey/complete"

    assert saved(app, participant_id) == ({1: 7, 2: 8, 3: 6, 4: 2}, "completed")
