import re

import pytest

from survey import create_app
from survey.demo import (
    CHANGED_ANSWERS,
    DEMO_SURVEY_ID,
    EXTENSION_KEY,
    PARTICIPANTS,
    SAMPLE_ANSWERS,
)

PARTICIPANT_A, PARTICIPANT_B, _ = PARTICIPANTS
DEMO_PATHS = [
    ("get", "/demo/"),
    ("get", "/demo/questionnaire"),
    ("get", "/demo/confirmation"),
    ("post", "/demo/questionnaire"),
    ("post", "/demo/survey-state"),
    ("post", "/demo/participant"),
    ("post", "/demo/reset"),
]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    # A developer's shell may have the demo enabled; tests set it explicitly.
    monkeypatch.delenv("SURVEY_DEMO_ENABLED", raising=False)
    monkeypatch.delenv("FLASK_DEBUG", raising=False)


@pytest.fixture
def demo_app():
    return create_app({"TESTING": True, "SURVEY_DEMO_ENABLED": True})


@pytest.fixture
def demo_client(demo_app):
    return demo_app.test_client()


@pytest.fixture
def token(demo_app):
    return demo_app.extensions[EXTENSION_KEY].csrf_token


@pytest.fixture
def store(demo_app):
    return demo_app.extensions[EXTENSION_KEY].store


def text(response) -> str:
    return " ".join(response.get_data(as_text=True).split())


def submit(client, token, answers):
    return client.post(
        "/demo/questionnaire",
        data={"csrf_token": token, **{k: str(v) for k, v in answers.items()}},
    )


# Disabled by default and in production


@pytest.mark.parametrize(("method", "path"), DEMO_PATHS)
def test_demo_routes_do_not_exist_by_default(client, method, path):
    assert getattr(client, method)(path).status_code == 404


def test_default_app_has_no_demo_store(app):
    assert EXTENSION_KEY not in app.extensions
    assert "survey_demo" not in app.blueprints


@pytest.mark.parametrize("value", ["", "0", "true", "yes"])
def test_only_exact_environment_flag_enables_demo(monkeypatch, value):
    monkeypatch.setenv("SURVEY_DEMO_ENABLED", value)
    app = create_app({"TESTING": True})
    assert app.test_client().get("/demo/").status_code == 404


def test_environment_flag_enables_demo_in_development(monkeypatch):
    monkeypatch.setenv("SURVEY_DEMO_ENABLED", "1")
    app = create_app({"TESTING": True})
    assert app.test_client().get("/demo/").status_code == 200


@pytest.mark.parametrize(("method", "path"), DEMO_PATHS)
def test_flag_is_ignored_outside_debug_and_testing(monkeypatch, caplog, method, path):
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    app = create_app({"SURVEY_DEMO_ENABLED": True})

    assert getattr(app.test_client(), method)(path).status_code == 404
    assert EXTENSION_KEY not in app.extensions
    assert "SURVEY_DEMO_ENABLED is ignored" in caplog.text


def test_flask_debug_option_enables_demo_without_testing_mode(monkeypatch):
    # "flask run --debug" sets FLASK_DEBUG before calling the app factory.
    monkeypatch.setenv("FLASK_DEBUG", "1")
    monkeypatch.setenv("SURVEY_DEMO_ENABLED", "1")
    app = create_app()

    assert not app.testing
    assert app.test_client().get("/demo/").status_code == 200


def test_demo_rejects_requests_after_leaving_development(demo_app, demo_client):
    demo_app.testing = False
    demo_app.debug = False
    assert demo_client.get("/demo/").status_code == 404


@pytest.mark.parametrize("address", ["192.168.1.20", "10.0.0.5", "203.0.113.9"])
def test_demo_is_local_only(demo_client, address):
    response = demo_client.get("/demo/", environ_base={"REMOTE_ADDR": address})
    assert response.status_code == 404


def test_homepage_is_unchanged_when_demo_enabled(demo_client):
    page = text(demo_client.get("/"))
    assert "<h1>Wellbeing survey</h1>" in page
    assert "Development demonstration" not in page


# State-changing actions are protected


@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("/demo/survey-state", {"state": "closed"}),
        ("/demo/participant", {"participant_id": PARTICIPANT_B}),
        ("/demo/reset", {}),
        ("/demo/questionnaire", {k: str(v) for k, v in SAMPLE_ANSWERS.items()}),
    ],
)
@pytest.mark.parametrize("bad_token", [None, "", "wrong-token"])
def test_state_changes_require_form_token(
    demo_client, demo_app, store, path, data, bad_token
):
    if bad_token is not None:
        data = {**data, "csrf_token": bad_token}

    assert demo_client.post(path, data=data).status_code == 400
    assert store.is_open(DEMO_SURVEY_ID)
    assert not store.is_completed(DEMO_SURVEY_ID, PARTICIPANT_A)
    assert demo_app.extensions[EXTENSION_KEY].participant_id == PARTICIPANT_A


@pytest.mark.parametrize(
    "path", ["/demo/survey-state", "/demo/reset", "/demo/participant"]
)
def test_state_changes_are_not_available_by_get(demo_client, path):
    assert demo_client.get(path).status_code == 405


@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("/demo/survey-state", {"state": "paused"}),
        ("/demo/participant", {"participant_id": "real-person@example.com"}),
    ],
)
def test_invalid_control_values_are_rejected(demo_client, token, path, data):
    assert demo_client.post(path, data={**data, "csrf_token": token}).status_code == 400


def test_each_app_has_its_own_token_and_data():
    first = create_app({"TESTING": True, "SURVEY_DEMO_ENABLED": True})
    second = create_app({"TESTING": True, "SURVEY_DEMO_ENABLED": True})
    assert (
        first.extensions[EXTENSION_KEY].csrf_token
        != second.extensions[EXTENSION_KEY].csrf_token
    )
    assert (
        first.extensions[EXTENSION_KEY].store
        is not second.extensions[EXTENSION_KEY].store
    )


# Dashboard and labelling


def test_dashboard_is_labelled_as_development_demonstration(demo_client, token):
    response = demo_client.get("/demo/")
    page = text(response)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert "<h1>Survey state demonstration</h1>" in page
    assert "Development demonstration" in page
    assert "not the real participant journey" in page
    assert 'class="ons-header' in page
    assert (
        'You are acting as <strong id="current-participant">Participant A (fictional)</strong>'
        in page
    )
    assert f'value="{token}"' in page


def test_forms_on_dashboard_all_carry_the_token(demo_client, token):
    page = demo_client.get("/demo/").get_data(as_text=True)
    forms = re.findall(r'<form method="post".*?</form>', page, re.S)
    assert forms
    assert all(f'name="csrf_token" value="{token}"' in form for form in forms)


# Journeys


def test_successful_submission_shows_confirmation(demo_client, token, store):
    form = demo_client.get("/demo/questionnaire")
    assert form.status_code == 200
    assert "Demonstration questionnaire" in text(form)
    for value in SAMPLE_ANSWERS.values():
        assert f'value="{value}"' in form.get_data(as_text=True)

    response = submit(demo_client, token, SAMPLE_ANSWERS)
    assert response.status_code == 302
    assert response.location.endswith("/demo/confirmation")

    confirmation = text(demo_client.get("/demo/confirmation"))
    assert "<h1>Answers submitted</h1>" in confirmation
    assert "can no longer be changed" in confirmation
    assert "Development demonstration" in confirmation
    assert store.submitted_answers(DEMO_SURVEY_ID, PARTICIPANT_A) == SAMPLE_ANSWERS


def test_confirmation_without_submission_returns_to_questionnaire(demo_client):
    response = demo_client.get("/demo/confirmation")
    assert response.status_code == 302
    assert response.location.endswith("/demo/questionnaire")


@pytest.mark.parametrize("second", [SAMPLE_ANSWERS, CHANGED_ANSWERS])
def test_duplicate_or_changed_submission_is_rejected(demo_client, token, store, second):
    submit(demo_client, token, SAMPLE_ANSWERS)

    response = submit(demo_client, token, second)

    assert response.status_code == 200
    page = text(response)
    assert "<h1>Already completed</h1>" in page
    assert "Your answers cannot be changed" in page
    assert "Development demonstration" in page
    assert response.headers["Cache-Control"] == "no-store"
    assert store.submitted_answers(DEMO_SURVEY_ID, PARTICIPANT_A) == SAMPLE_ANSWERS


def test_returning_completed_participant_sees_already_completed(demo_client, token):
    submit(demo_client, token, SAMPLE_ANSWERS)
    demo_client.post(
        "/demo/participant", data={"csrf_token": token, "participant_id": PARTICIPANT_B}
    )
    demo_client.post(
        "/demo/participant", data={"csrf_token": token, "participant_id": PARTICIPANT_A}
    )

    response = demo_client.get("/demo/questionnaire")

    assert response.status_code == 200
    assert "<h1>Already completed</h1>" in text(response)


def test_closed_survey_shows_closed_page_and_rejects_save(demo_client, token, store):
    response = demo_client.post(
        "/demo/survey-state", data={"csrf_token": token, "state": "closed"}
    )
    assert response.status_code == 302
    assert "The demonstration survey is <strong>closed</strong>" in text(
        demo_client.get("/demo/")
    )

    entry = demo_client.get("/demo/questionnaire")
    save = submit(demo_client, token, SAMPLE_ANSWERS)

    for response in (entry, save):
        assert response.status_code == 403
        assert "<h1>Survey closed</h1>" in text(response)
        assert "Development demonstration" in text(response)
    assert not store.is_completed(DEMO_SURVEY_ID, PARTICIPANT_A)


def test_completed_takes_precedence_over_closed(demo_client, token):
    submit(demo_client, token, SAMPLE_ANSWERS)
    demo_client.post(
        "/demo/survey-state", data={"csrf_token": token, "state": "closed"}
    )

    assert "<h1>Already completed</h1>" in text(demo_client.get("/demo/questionnaire"))
    assert "<h1>Already completed</h1>" in text(
        submit(demo_client, token, CHANGED_ANSWERS)
    )


def test_reopening_does_not_unlock_completed_participant(demo_client, token, store):
    submit(demo_client, token, SAMPLE_ANSWERS)
    for state in ("closed", "open"):
        demo_client.post(
            "/demo/survey-state", data={"csrf_token": token, "state": state}
        )

    assert "<h1>Already completed</h1>" in text(
        submit(demo_client, token, CHANGED_ANSWERS)
    )
    assert store.submitted_answers(DEMO_SURVEY_ID, PARTICIPANT_A) == SAMPLE_ANSWERS


def test_switching_participant_allows_their_own_submission(demo_client, token, store):
    submit(demo_client, token, SAMPLE_ANSWERS)
    demo_client.post(
        "/demo/participant", data={"csrf_token": token, "participant_id": PARTICIPANT_B}
    )

    assert "Participant B (fictional)" in text(demo_client.get("/demo/"))
    assert demo_client.get("/demo/questionnaire").status_code == 200
    assert submit(demo_client, token, CHANGED_ANSWERS).status_code == 302
    assert store.submitted_answers(DEMO_SURVEY_ID, PARTICIPANT_A) == SAMPLE_ANSWERS
    assert store.submitted_answers(DEMO_SURVEY_ID, PARTICIPANT_B) == CHANGED_ANSWERS


def test_reset_clears_submissions_reopens_and_selects_first_participant(
    demo_app, demo_client, token, store
):
    submit(demo_client, token, SAMPLE_ANSWERS)
    demo_client.post(
        "/demo/participant", data={"csrf_token": token, "participant_id": PARTICIPANT_B}
    )
    demo_client.post(
        "/demo/survey-state", data={"csrf_token": token, "state": "closed"}
    )

    response = demo_client.post("/demo/reset", data={"csrf_token": token})

    assert response.status_code == 302
    assert store.is_open(DEMO_SURVEY_ID)
    assert not store.is_completed(DEMO_SURVEY_ID, PARTICIPANT_A)
    assert demo_app.extensions[EXTENSION_KEY].participant_id == PARTICIPANT_A
    assert "Demonstration data reset." in text(demo_client.get(response.location))


@pytest.mark.parametrize("value", ["", "11", "-1", "five", "7.5"])
def test_invalid_answer_is_not_submitted(demo_client, token, store, value):
    answers = {**SAMPLE_ANSWERS, "happiness": value}

    response = submit(demo_client, token, answers)

    assert response.status_code == 400
    page = text(response)
    assert "There is a problem with your answers" in page
    assert "Enter a whole number from 0 to 10" in page
    assert '<a href="#happiness"' in page
    assert not store.is_completed(DEMO_SURVEY_ID, PARTICIPANT_A)


def test_demo_answers_are_escaped(demo_client, token):
    response = submit(
        demo_client, token, {**SAMPLE_ANSWERS, "anxiety": "<script>x</script>"}
    )
    page = response.get_data(as_text=True)
    assert "<script>x</script>" not in page
    assert "&lt;script&gt;x&lt;/script&gt;" in page
