"""Tests for card 2: participant sign-in and authentication.

The Flask test client doesn't run JavaScript, so every test that posts the form
also shows that sign-in works without JavaScript.
"""

import logging
import sqlite3

import pytest

from survey import auth
from survey.models import Participant, create_participants, db, generate_code, hash_code


@pytest.fixture
def code(app) -> str:
    """A real access code, made the same way as the participants create command."""
    with app.app_context():
        _participant_id, code = create_participants(1)[0]
    return code


def signed_in_as(client) -> str | None:
    with client.session_transaction() as session:
        return session.get("participant_id")


def participant_id_for(app, code) -> str:
    with app.app_context():
        return Participant.find_by_code(code).id


# A participant must sign in before accessing the survey questions.


@pytest.mark.parametrize(
    "url",
    ["/survey/", "/survey/question/1", "/survey/check-answers", "/survey/complete"],
)
def test_survey_pages_send_a_signed_out_visitor_to_sign_in(client, url):
    response = client.get(url, follow_redirects=True)

    assert response.request.path == "/sign-in"
    assert "Enter your 12-character access code" in response.get_data(as_text=True)


def test_after_signing_in_the_participant_can_see_the_questions(client, code):
    client.post("/sign-in", data={"access-code": code})

    assert client.get("/survey/question/1").status_code == 200


# The invitation link: /start#CODE. The code is after the "#", so the server never sees it.


def test_the_start_page_has_the_form_and_loads_the_script_that_reads_the_code(client):
    response = client.get("/start")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert '<form method="post" action="/sign-in"' in page
    assert 'name="access-code"' in page
    assert 'src="/static/start.js"' in page


def test_the_sign_in_page_itself_does_not_load_the_script(client):
    assert "start.js" not in client.get("/sign-in").get_data(as_text=True)


def test_the_script_reads_the_code_from_the_fragment_and_posts_it(client):
    script = client.get("/static/start.js").get_data(as_text=True)

    assert "window.location.hash" in script
    assert "form.submit()" in script
    assert "history.replaceState" in script  # removes the code from the address bar


def test_a_code_in_the_query_string_does_not_sign_in(client, code):
    response = client.get(f"/start?code={code}")

    assert response.status_code == 200  # the form, not a redirect
    assert signed_in_as(client) is None


def test_the_links_in_the_csv_put_the_code_after_a_hash(app, tmp_path):
    csv_file = tmp_path / "codes.csv"

    result = app.test_cli_runner().invoke(
        args=[
            "participants",
            "create",
            "2",
            "--output",
            str(csv_file),
            "--base-url",
            "https://survey.example",
        ]
    )

    assert result.exit_code == 0
    rows = csv_file.read_text().strip().splitlines()[1:]
    assert len(rows) == 2
    for row in rows:
        _participant_id, access_code, link = row.split(",")
        assert link == f"https://survey.example/start#{access_code}"
        assert "?" not in link


# A sign-in form that works without JavaScript.


def test_sign_in_page_has_a_plain_form_with_a_start_questionnaire_button(client):
    page = client.get("/sign-in").get_data(as_text=True)

    assert '<form method="post" action="/sign-in"' in page
    assert 'name="access-code"' in page
    assert 'type="submit"' in page
    assert "Start questionnaire" in page


def test_the_form_signs_the_participant_in(app, client, code):
    response = client.post("/sign-in", data={"access-code": code})

    assert response.status_code == 302
    assert response.location == "/survey/"
    assert signed_in_as(client) == participant_id_for(app, code)


@pytest.mark.parametrize(
    "typed, message",
    [
        (None, auth.ERROR_MISSING),
        ("   ", auth.ERROR_MISSING),
        ("ABCD", auth.ERROR_LENGTH),
        ("ABCD-EFGH-JKMN-P", auth.ERROR_LENGTH),
        ("AAAA-BBBB-CCCC", auth.ERROR_NOT_RECOGNISED),
    ],
)
def test_the_form_shows_an_ons_error_for_a_wrong_code(client, typed, message):
    data = {} if typed is None else {"access-code": typed}

    response = client.post("/sign-in", data=data)

    assert response.status_code == 400
    page = response.get_data(as_text=True)
    assert "There is a problem with this page" in page
    assert message in page
    assert 'href="#access-code-error"' in page
    assert "<title>Error: Sign in" in page
    assert signed_in_as(client) is None


def test_the_error_page_does_not_show_the_code_that_was_typed(client):
    page = client.post("/sign-in", data={"access-code": "QQQQ-WWWW-EEEE"}).get_data(
        as_text=True
    )

    assert "QQQQ" not in page


def test_a_revoked_code_gets_the_same_message_as_a_wrong_code(app, client, code):
    with app.app_context():
        Participant.find_by_code(code).status = "revoked"
        db.session.commit()

    response = client.post("/sign-in", data={"access-code": code})

    assert response.status_code == 400
    assert auth.ERROR_NOT_RECOGNISED in response.get_data(as_text=True)
    assert signed_in_as(client) is None


def test_signing_in_replaces_the_old_session(client, code):
    with client.session_transaction() as session:
        session["participant_id"] = "someone-else"
        session["other"] = "old value"

    client.post("/sign-in", data={"access-code": code})

    with client.session_transaction() as session:
        assert session["participant_id"] != "someone-else"
        assert "other" not in session


def test_signing_in_again_carries_on_where_the_participant_left_off(app, code):
    first_visit = app.test_client()
    first_visit.post("/sign-in", data={"access-code": code})
    first_visit.post("/survey/question/1", data={"score": "7"})

    # Later, in a new browser, with the same code.
    second_visit = app.test_client()
    second_visit.post("/sign-in", data={"access-code": code})

    assert second_visit.get("/survey/continue").location == "/survey/question/2"


# The pages that take a code must not be cached or leak the address.


def test_pages_that_take_a_code_are_not_cached_and_send_no_referrer(client, code):
    responses = [
        client.get("/sign-in"),
        client.get("/start"),
        client.post("/sign-in", data={"access-code": "AAAA-BBBB-CCCC"}),
        client.post("/sign-in", data={"access-code": code}),
    ]

    for response in responses:
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["Referrer-Policy"] == "no-referrer"


# Plaintext credentials are never saved in the database, or written to the logs.


def test_the_database_stores_a_hash_and_never_the_code(app):
    with app.app_context():
        codes = [code for _id, code in create_participants(3)]
        database_file = db.engine.url.database

    with sqlite3.connect(database_file) as conn:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        ]
        stored = " ".join(
            str(value)
            for t in tables
            for row in conn.execute(f"SELECT * FROM {t}")
            for value in row
        )

    for code in codes:
        assert code not in stored
        assert auth.clean_code(code) not in stored
        assert hash_code(code) in stored  # proves the test really read the table


@pytest.fixture
def log_everything(caplog):
    """Turn logging up to DEBUG before the app is made, so that SQLAlchemy
    logs every query and its parameters. Request this before `app`."""
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy keeps its own logger at WARNING, so turn it up as well.
    caplog.set_level(logging.INFO, logger="sqlalchemy.engine")


def test_the_access_code_is_never_written_to_the_logs(
    log_everything, app, client, caplog
):
    with app.app_context():
        _id, code = create_participants(1)[0]
    caplog.clear()

    client.get("/start")
    client.post("/sign-in", data={"access-code": "AAAA-BBBB-CCCC"})  # wrong code
    client.post("/sign-in", data={"access-code": "ZZZZ-ZZZZ"})  # wrong length
    client.post("/sign-in", data={"access-code": code})  # the real code

    assert "Sign-in failed" in caplog.text  # proves the log was being written
    assert "SELECT" in caplog.text  # and so were the database queries
    for secret in [
        code,
        auth.clean_code(code),
        "AAAA-BBBB-CCCC",
        "AAAABBBBCCCC",
        "ZZZZ",
    ]:
        assert secret not in caplog.text


# Signing out.


def test_a_signed_in_participant_can_sign_out(client, code):
    client.post("/sign-in", data={"access-code": code})

    response = client.post("/sign-out")

    assert response.status_code == 302
    assert response.location == "/sign-in"
    assert signed_in_as(client) is None
    assert client.get("/survey/question/1").location == "/sign-in"


def test_signing_out_does_not_work_with_a_link(client):
    assert client.get("/sign-out").status_code == 405


def test_the_sign_out_button_only_shows_when_signed_in(client, code):
    assert "Sign out" not in client.get("/sign-in").get_data(as_text=True)

    client.post("/sign-in", data={"access-code": code})

    page = client.get("/survey/").get_data(as_text=True)
    assert '<form method="post" action="/sign-out"' in page
    assert "Sign out" in page


# Help for a participant who is stuck.


def test_the_sign_in_page_links_to_the_help_page(client):
    page = client.get("/sign-in").get_data(as_text=True)

    assert 'href="/sign-in/help"' in page
    assert "Problems signing in?" in page


def test_the_help_page_uses_the_ons_layout(client):
    response = client.get("/sign-in/help")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "<h1>Problems signing in?</h1>" in page
    assert 'class="ons-header' in page


def test_the_help_page_shows_the_support_contact_when_one_is_set(app):
    assert "Contact the team that sent your invitation" in app.test_client().get(
        "/sign-in/help"
    ).get_data(as_text=True)

    app.config["SUPPORT_CONTACT"] = "the survey team on 0123 456 7890"
    assert "Contact the survey team on 0123 456 7890." in app.test_client().get(
        "/sign-in/help"
    ).get_data(as_text=True)


def test_the_code_length_matches_the_codes_that_are_made():
    assert len(auth.clean_code(generate_code())) == auth.CODE_LENGTH
