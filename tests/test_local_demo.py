"""The local demonstration: disabled outside approved local development.

Also checks that no development-only route is reachable in a hosted
configuration, including the existing /demo routes.
"""

import secrets

import pytest

import survey.composition
from survey import create_app
from survey.local_demo import FICTIONAL_PARTICIPANTS, LOCAL_DEMO_SURVEY_ID
from tests.invitation_harness import field_value, form_token

DEV_ROUTES = ("/dev/invitations", "/demo/")


@pytest.fixture
def no_hosting_variables(monkeypatch):
    for name in ("CODESPACES", "SURVEY_LOCAL_DEMO", "SURVEY_DEMO_ENABLED"):
        monkeypatch.delenv(name, raising=False)

    def refuse(*args, **kwargs):
        raise AssertionError("the demonstration must not connect to MongoDB")

    monkeypatch.setattr(survey.composition, "MongoClient", refuse)


def demo_app(**config):
    settings = {"TESTING": True, "SURVEY_LOCAL_DEMO": True}
    settings.update(config)
    return create_app(settings)


def dev_rules(app):
    return {
        rule.rule
        for rule in app.url_map.iter_rules()
        if rule.rule.startswith(("/dev", "/demo"))
    }


def test_disabled_by_default(no_hosting_variables):
    app = create_app({"TESTING": True})

    assert dev_rules(app) == set()
    for url in DEV_ROUTES:
        assert app.test_client().get(url).status_code == 404


def test_ignored_outside_debug_and_testing(no_hosting_variables, monkeypatch, caplog):
    monkeypatch.setenv("SURVEY_LOCAL_DEMO", "1")
    monkeypatch.setenv("SURVEY_DEMO_ENABLED", "1")

    app = create_app({"SECRET_KEY": secrets.token_hex(32)})

    assert dev_rules(app) == set()
    assert "SURVEY_LOCAL_DEMO is ignored" in caplog.text


def test_ignored_in_codespaces_even_in_debug(no_hosting_variables, monkeypatch):
    monkeypatch.setenv("CODESPACES", "true")

    app = demo_app()

    assert "/dev/invitations" not in dev_rules(app)


@pytest.mark.parametrize("address", ["10.0.0.5", "192.168.1.20", "203.0.113.9"])
def test_remote_addresses_are_refused(no_hosting_variables, address):
    client = demo_app().test_client()

    response = client.get("/dev/invitations", environ_base={"REMOTE_ADDR": address})

    assert response.status_code == 404


@pytest.mark.parametrize(
    "header",
    [
        {"X-Forwarded-For": "203.0.113.9"},
        {"X-Forwarded-Host": "name-5000.app.github.dev"},
        {"X-Forwarded-Proto": "https"},
        {"Forwarded": "for=203.0.113.9"},
    ],
)
def test_requests_through_a_proxy_or_port_forwarder_are_refused(
    no_hosting_variables, header
):
    client = demo_app().test_client()

    assert client.get("/dev/invitations", headers=header).status_code == 404


def test_state_changes_need_the_form_token(no_hosting_variables):
    client = demo_app().test_client()

    assert client.post("/dev/survey-state", data={"state": "closed"}).status_code == 400


def test_complete_demonstration_journey(no_hosting_variables):
    app = demo_app()
    services = app.extensions["local_demo"]
    client = app.test_client()

    page = client.get("/dev/invitations")
    assert page.status_code == 200
    assert page.headers["Cache-Control"] == "no-store"
    assert "Local demonstration" in page.get_data(as_text=True)
    assert "@" not in page.get_data(as_text=True).split("<main")[1].split("</main>")[0]
    link = services.links["TEST-PART-AAAA"]
    assert link.startswith(
        "http://127.0.0.1:5000/sign-in?participant_id=TEST-PART-AAAA"
    )
    assert set(services.links) == set(FICTIONAL_PARTICIPANTS)
    assert "access_code" not in str(services.participants.records).replace(
        "access_code_hash", ""
    )

    path = link.removeprefix("http://127.0.0.1:5000")
    for browser in (client, app.test_client()):  # the link works twice
        opened = browser.get(path)
        signed_in = browser.post(
            "/sign-in",
            data={
                "csrf_token": form_token(opened),
                "participant_id": field_value(opened, "participant_id"),
                "access_code": field_value(opened, "access_code"),
            },
        )
        assert signed_in.status_code == 303
        assert browser.get("/questions/1").status_code == 200
    assert app.config["SURVEY_ID"] == LOCAL_DEMO_SURVEY_ID

    client.post(
        "/dev/survey-state",
        data={
            "csrf_token": form_token(client.get("/dev/invitations")),
            "state": "closed",
        },
    )
    assert client.get("/questions/1").status_code == 403


def test_existing_demo_routes_also_refuse_forwarded_requests(no_hosting_variables):
    app = create_app({"TESTING": True, "SURVEY_DEMO_ENABLED": True})
    client = app.test_client()

    assert client.get("/demo/").status_code == 200
    assert (
        client.get("/demo/", headers={"X-Forwarded-For": "203.0.113.9"}).status_code
        == 404
    )
