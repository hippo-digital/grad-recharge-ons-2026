"""Survey state: answers lock on submit, "already completed", and the survey window."""

from datetime import UTC, datetime, timedelta

import pytest

from survey import create_app
from survey.models import Participant, create_participants, db

PAST = (datetime.now(UTC) - timedelta(days=1)).isoformat()
FUTURE = (datetime.now(UTC) + timedelta(days=1)).isoformat()


def make_app(tmp_path, **settings):
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "test.db").as_posix(),
            **settings,
        }
    )


def make_participant(app) -> tuple[str, str]:
    with app.app_context():
        return create_participants(1)[0]


def sign_in(client, code):
    return client.post("/sign-in", data={"access-code": code})


def answer_all(client, scores=(7, 8, 6, 2)):
    for number, score in enumerate(scores, start=1):
        client.post(f"/survey/question/{number}", data={"score": str(score)})


def status_of(app, participant_id):
    with app.app_context():
        participant = db.session.get(Participant, participant_id)
        return participant.status, (
            participant.q1,
            participant.q2,
            participant.q3,
            participant.q4,
        )


def page(response):
    return response.get_data(as_text=True)


# "Already completed"


def test_submitting_shows_thank_you(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    _, code = make_participant(app)
    sign_in(client, code)
    answer_all(client)

    client.post("/survey/check-answers")
    text = page(client.get("/survey/complete"))

    assert "Thank you, your answers have been submitted" in text
    assert "already completed" not in text


def test_signing_in_again_after_submitting_shows_already_completed(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    _, code = make_participant(app)
    sign_in(client, code)
    answer_all(client)
    client.post("/survey/check-answers")
    client.post("/sign-out")

    response = sign_in(client, code)
    assert client.get(response.location).location == "/survey/complete"
    text = page(client.get("/survey/complete"))

    assert "You have already completed this survey" in text
    assert "Thank you" not in text


def test_submitting_twice_doesnt_show_thank_you_again(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    _, code = make_participant(app)
    sign_in(client, code)
    answer_all(client)
    client.post("/survey/check-answers")

    # A second browser signs in with the same code and tries to submit.
    other = app.test_client()
    sign_in(other, code)
    assert other.post("/survey/check-answers").location == "/survey/complete"
    assert "already completed" in page(other.get("/survey/complete"))


# Opening and closing the survey


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"SURVEY_OPEN": True},
        {"SURVEY_OPENS_AT": PAST},
        {"SURVEY_CLOSES_AT": FUTURE},
        {"SURVEY_OPENS_AT": PAST, "SURVEY_CLOSES_AT": FUTURE},
    ],
)
def test_participant_can_answer_and_submit_while_the_survey_is_open(tmp_path, settings):
    app = make_app(tmp_path, **settings)
    client = app.test_client()
    participant_id, code = make_participant(app)

    sign_in(client, code)
    answer_all(client)
    assert client.post("/survey/check-answers").location == "/survey/complete"
    assert status_of(app, participant_id) == ("completed", (7, 8, 6, 2))
    assert client.get("/survey-closed").location == "/sign-in"


@pytest.mark.parametrize(
    "settings, heading",
    [
        ({"SURVEY_OPEN": False}, "This survey is closed"),
        ({"SURVEY_CLOSES_AT": PAST}, "This survey is closed"),
        ({"SURVEY_OPENS_AT": FUTURE}, "This survey is not open yet"),
        # The switch wins over the dates.
        (
            {"SURVEY_OPEN": False, "SURVEY_OPENS_AT": PAST, "SURVEY_CLOSES_AT": FUTURE},
            "This survey is closed",
        ),
    ],
)
def test_nobody_can_sign_in_outside_the_survey_window(tmp_path, settings, heading):
    app = make_app(tmp_path, **settings)
    client = app.test_client()
    _, code = make_participant(app)

    for response in (
        client.get("/sign-in"),
        client.get("/start"),
        sign_in(client, code),
    ):
        assert response.location == "/survey-closed"
    with client.session_transaction() as session:
        assert "participant_id" not in session
    assert heading in page(client.get("/survey-closed"))


def test_the_opening_time_shows_before_the_survey_opens(tmp_path):
    app = make_app(tmp_path, SURVEY_OPENS_AT="2099-01-11T09:00:00+00:00")
    assert "11 January 2099 at 09:00" in page(app.test_client().get("/survey-closed"))


def test_answers_cant_be_saved_or_submitted_after_the_survey_closes(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    participant_id, code = make_participant(app)
    sign_in(client, code)
    answer_all(client, (7, 8, 6))

    # The survey closes while the participant is answering.
    app.config["SURVEY_OPEN"] = False

    for url in [
        "/survey/",
        "/survey/continue",
        "/survey/question/1",
        "/survey/check-answers",
    ]:
        assert client.get(url).location == "/survey-closed"
    assert (
        client.post("/survey/question/4", data={"score": "2"}).location
        == "/survey-closed"
    )
    assert client.post("/survey/check-answers").location == "/survey-closed"
    assert status_of(app, participant_id) == ("in_progress", (7, 8, 6, None))


def test_a_finished_participant_still_sees_completed_after_the_survey_closes(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    _, code = make_participant(app)
    sign_in(client, code)
    answer_all(client)
    client.post("/survey/check-answers")

    app.config["SURVEY_OPEN"] = False

    assert client.get("/survey/question/1").location == "/survey/complete"
    assert client.get("/survey/complete").status_code == 200


def test_the_survey_can_reopen(tmp_path):
    app = make_app(tmp_path, SURVEY_OPEN=False)
    client = app.test_client()
    _, code = make_participant(app)
    assert sign_in(client, code).location == "/survey-closed"

    app.config["SURVEY_OPEN"] = True
    assert sign_in(client, code).location == "/survey/"


def test_the_switch_can_be_set_with_an_environment_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASK_SURVEY_OPEN", "false")
    app = make_app(tmp_path)
    assert app.config["SURVEY_OPEN"] is False
    assert app.test_client().get("/sign-in").location == "/survey-closed"


def test_a_closing_time_before_the_opening_time_stops_the_app(tmp_path):
    with pytest.raises(
        ValueError, match="SURVEY_CLOSES_AT must be after SURVEY_OPENS_AT"
    ):
        make_app(tmp_path, SURVEY_OPENS_AT=FUTURE, SURVEY_CLOSES_AT=PAST)


def test_a_time_without_a_time_zone_is_read_as_utc(tmp_path):
    past = (datetime.now(UTC) - timedelta(hours=1)).replace(tzinfo=None).isoformat()
    app = make_app(tmp_path, SURVEY_CLOSES_AT=past)
    assert app.test_client().get("/sign-in").location == "/survey-closed"
