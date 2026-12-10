"""Credentials, participant IDs and answers must not reach the logs.

Three kinds of test:

- The request-log filter, including a real local development server.
- The provisional participant journey (identity doubles, no real sign-in).
- The real sign-in route: the reusable invitation link, with in-memory
  services (tests/invitation_harness.py).

All credentials are fictional and generated at run time.
"""

import logging
import re
import secrets
import socket
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest
from werkzeug.serving import make_server

from survey import create_app
from survey.log_privacy import (
    QUERY_REMOVED,
    RemoveQueryStrings,
    install_request_log_redaction,
    remove_query_strings,
)
from survey.survey_state import SurveyStateService
from tests.conftest import FakeStore
from tests.journey_doubles import (
    PARTICIPANT_A,
    SURVEY_ID,
    InMemoryDraftStore,
    SessionBoundIdentity,
)
from tests.test_sign_out import answer_all, sign_out, submit, token_from

KEYS = ("life_satisfaction", "worthwhile", "happiness", "anxiety")


def fictional_participant_id():
    return "-".join(secrets.token_hex(2).upper() for _ in range(3))


def fictional_password():
    return "fictional-" + secrets.token_hex(8)


@pytest.fixture
def journey():
    return SimpleNamespace(
        store=FakeStore(), drafts=InMemoryDraftStore(), identity=SessionBoundIdentity()
    )


@pytest.fixture
def app(journey):
    return create_app(
        {"TESTING": True, "SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": SURVEY_ID},
        survey_service=SurveyStateService(journey.store),
        draft_store=journey.drafts,
        identity=journey.identity,
    )


# The request-log filter

Q = QUERY_REMOVED


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            '"GET /sign-in?participant_id=ABCD-EFGH-JKMN HTTP/1.1" 200 -',
            f'"GET /sign-in{Q} HTTP/1.1" 200 -',
        ),
        (
            '"GET /x?token=abc&password=def&email=a@b.example HTTP/1.1" 302 -',
            f'"GET /x{Q} HTTP/1.1" 302 -',
        ),
        # No parameter is trusted, including one the app uses.
        (
            '"GET /questions/2?change=1 HTTP/1.1" 200 -',
            f'"GET /questions/2{Q} HTTP/1.1" 200 -',
        ),
        (
            '"GET /questions/2?change=ABCD-EFGH-JKMN HTTP/1.1" 200 -',
            f'"GET /questions/2{Q} HTTP/1.1" 200 -',
        ),
        ('"GET /?ABCD-EFGH-JKMN HTTP/1.1" 200 -', f'"GET /{Q} HTTP/1.1" 200 -'),
        ('"GET /a? HTTP/1.1" 200 -', f'"GET /a{Q} HTTP/1.1" 200 -'),
        # Percent-encoded "?", in either case.
        (
            '"GET /sign-in%3Fparticipant_id%3DABCD HTTP/1.1" 404 -',
            f'"GET /sign-in{Q} HTTP/1.1" 404 -',
        ),
        (
            '"GET /sign-in%3fid=ABCD HTTP/1.1" 404 -',
            f'"GET /sign-in{Q} HTTP/1.1" 404 -',
        ),
        # Malformed request lines are logged as they arrived.
        (
            '"GET /sign-in?participant_id=AB CD EF HTTP/1.1" 400 -',
            f'"GET /sign-in{Q} HTTP/1.1" 400 -',
        ),
        ('"GET /sign-in?participant_id=ABCD" 400 -', f'"GET /sign-in{Q}" 400 -'),
        # Colour codes from the development server.
        (
            '"\x1b[33mGET /sign-in?participant_id=X HTTP/1.1\x1b[0m" 404 -',
            f'"\x1b[33mGET /sign-in{Q} HTTP/1.1\x1b[0m" 404 -',
        ),
        # gunicorn's default format also logs the referring page.
        (
            '1.2.3.4 - - [t] "GET /a?x=1 HTTP/1.1" 200 5 "https://h/sign-in?participant_id=X" "UA"',
            f'1.2.3.4 - - [t] "GET /a{Q} HTTP/1.1" 200 5 "https://h/sign-in{Q}" "UA"',
        ),
        # Lines without a query are unchanged.
        (
            '"POST /check-answers HTTP/1.1" 302 -',
            '"POST /check-answers HTTP/1.1" 302 -',
        ),
        (" * Running on http://127.0.0.1:5000", " * Running on http://127.0.0.1:5000"),
    ],
)
def test_query_strings_are_removed(line, expected):
    assert remove_query_strings(line) == expected


def test_filter_is_installed_once_on_request_loggers(app):
    install_request_log_redaction()
    create_app({"TESTING": True})
    for name in ("werkzeug", "gunicorn.access"):
        filters = logging.getLogger(name).filters
        assert sum(isinstance(f, RemoveQueryStrings) for f in filters) == 1


def test_filter_handles_lazy_arguments(caplog):
    logger = logging.getLogger("werkzeug")
    with caplog.at_level(logging.INFO, logger="werkzeug"):
        logger.info('%s - - "%s" %s', "127.0.0.1", "GET /a?participant_id=Q", 200)

    assert caplog.messages == [f'127.0.0.1 - - "GET /a{Q}" 200']


def serve(app):
    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_development_server_request_log_has_no_identifiers(app, caplog):
    participant_id, password = fictional_participant_id(), fictional_password()
    paths = [
        f"/sign-in?participant_id={participant_id}",
        f"/sign-in?participant_id={participant_id}&password={password}",
        f"/sign-in%3Fparticipant_id%3D{participant_id}",
        f"/questions/2?change={participant_id}",
        "/questions/2",
    ]
    raw_lines = [
        f"GET /sign-in?participant_id={participant_id} {password} HTTP/1.1\r\n\r\n",
        f"GET /sign-in?participant_id={participant_id}\r\n\r\n",
    ]
    with caplog.at_level(logging.INFO, logger="werkzeug"):
        server, thread = serve(app)
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            for path in paths:
                try:
                    urllib.request.urlopen(base + path, timeout=5).close()
                except urllib.error.HTTPError:
                    pass  # 404 and 401 responses are still logged
            for raw in raw_lines:
                with socket.create_connection(
                    ("127.0.0.1", server.server_port), 5
                ) as s:
                    s.sendall(raw.encode())
                    s.recv(1024)
        finally:
            server.shutdown()
            thread.join(timeout=5)

    request_lines = [
        r.getMessage()
        for r in caplog.records
        if r.name == "werkzeug" and '"' in r.getMessage()
    ]
    assert len(request_lines) >= len(paths) + len(raw_lines)  # logging still works
    log = "\n".join(request_lines)
    assert participant_id not in log
    assert password not in log
    assert f"GET /sign-in{Q} HTTP/1.1" in log
    plain = re.sub(r"\[[0-9;]*m", "", log)
    assert '"GET /questions/2 HTTP/1.1" 401' in plain  # method, path, status kept


# The provisional participant journey


def test_journey_logs_no_identifiers_tokens_or_answers(app, journey, caplog):
    client = app.test_client()
    with caplog.at_level(logging.DEBUG):
        journey.identity.sign_in_for_test(client, PARTICIPANT_A)
        form_token = token_from(client.get("/questions/1"))
        session_reference = next(iter(journey.identity.active))
        cookie = client.get_cookie("session").value
        answer_all(client)
        submit(client)
        client.get("/confirmation")
        client.post("/sign-out", data={"csrf_token": "not-the-token"})
        journey.identity.sign_in_for_test(client, PARTICIPANT_A)
        journey.drafts.fail = True  # an error path that does log
        assert client.get("/questions/1").status_code == 200  # completed page
        journey.store.submissions.clear()
        assert client.get("/questions/1").status_code == 503
        journey.drafts.fail = False
        sign_out(client)
        client.get("/questions/1")

    assert any(r.levelno >= logging.ERROR for r in caplog.records), "no log to check"
    log = caplog.text
    for value in (PARTICIPANT_A, form_token, session_reference, cookie, *KEYS):
        assert value not in log


# The real sign-in route
#
# The sign-in owner provides a fixture named "sign_in_harness" (in
# tests/conftest.py) that returns an object with these attributes, using
# fictional participants and in-memory storage:
#
#   app                       the app with the real sign-in route and identity
#   sign_in_url               the page the participant opens to sign in, with
#                             any credential in the query string
#   attempt_invalid_sign_in   (client) -> response; must not sign in
#   attempt_valid_sign_in     (client) -> response; must sign in
#   secrets                   (*clients) -> every value that must never be
#                             logged: participant IDs, tokens and their
#                             hashes, session references
#
# Before sign-in was integrated the harness described a password form
# (valid_form and invalid_form posted to /sign-in). The steps are now methods,
# so the same checks apply to any sign-in method: today the invitation link,
# whose form posts to /invitation.


SIGN_IN_POST_ROUTES = ("/sign-in", "/invitation")


def _has_sign_in_route(app):
    return any(
        rule.rule in SIGN_IN_POST_ROUTES and "POST" in rule.methods
        for rule in app.url_map.iter_rules()
    )


@pytest.fixture
def real_sign_in(request):
    app = create_app({"TESTING": True, "SECRET_KEY": secrets.token_hex(32)})
    if not _has_sign_in_route(app):
        pytest.skip("BLOCKED: no sign-in POST route yet (authentication: Farah)")
    try:
        return request.getfixturevalue("sign_in_harness")
    except pytest.FixtureLookupError:
        pytest.fail(
            "A sign-in POST route exists, but no 'sign_in_harness' fixture is "
            "defined, so sign-in logging is untested. See "
            "tests/test_log_privacy.py."
        )


def test_sign_in_logs_no_credentials(real_sign_in, caplog):
    harness = real_sign_in
    client = harness.app.test_client()

    with caplog.at_level(logging.DEBUG):
        assert client.get(harness.sign_in_url).status_code < 500

        failed = harness.attempt_invalid_sign_in(client)
        assert failed.status_code not in (404, 405)
        assert client.get("/questions/1").status_code == 401, "invalid sign-in worked"

        succeeded = harness.attempt_valid_sign_in(client)
        assert succeeded.status_code not in (404, 405)
        assert client.get("/questions/1").status_code != 401, "valid sign-in failed"

    values = harness.secrets(client)
    assert values, "the harness must list the values to look for"
    for value in values:
        assert value not in caplog.text


def test_sign_in_request_log_has_no_credentials(real_sign_in, caplog):
    harness = real_sign_in
    with caplog.at_level(logging.INFO, logger="werkzeug"):
        server, thread = serve(harness.app)
        try:
            url = f"http://127.0.0.1:{server.server_port}{harness.sign_in_url}"
            try:
                urllib.request.urlopen(url, timeout=5).close()
            except urllib.error.HTTPError:
                pass
        finally:
            server.shutdown()
            thread.join(timeout=5)

    assert any(r.name == "werkzeug" for r in caplog.records)
    for value in harness.secrets():
        assert value not in caplog.text
