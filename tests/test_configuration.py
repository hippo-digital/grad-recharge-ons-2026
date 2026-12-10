"""Environment configuration, production composition and fail-closed startup.

No test connects to MongoDB: MongoClient is replaced, and
the production services are only built when a test asks for them.
"""

import secrets

import pytest

import survey.composition
from survey import create_app
from survey.composition import LazyDraftStore, ProductionServices
from survey.drafts import DraftStorageError
from survey.server_sessions import SESSION_KEY, ServerSessionIdentity
from survey.settings import ConfigurationError, check_base_url
from tests.invitation_harness import form_token

PRODUCTION_VARIABLES = (
    "FLASK_SECRET_KEY",
    "SURVEY_ID",
    "MONGODB_URI",
    "MONGODB_DATABASE",
    "SURVEY_BASE_URL",
    "SURVEY_LOCAL_DEMO",
    "SURVEY_DEMO_ENABLED",
    "CODESPACES",
)


@pytest.fixture
def clean_environment(monkeypatch):
    for name in PRODUCTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    connections = []

    class RefuseMongoClient:
        def __init__(self, *args, **kwargs):
            connections.append(args)
            raise AssertionError("the test must not connect to MongoDB")

    monkeypatch.setattr(survey.composition, "MongoClient", RefuseMongoClient)
    return connections


# Base URL


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://survey.example.gov.uk", "https://survey.example.gov.uk"),
        ("https://survey.example.gov.uk/", "https://survey.example.gov.uk"),
        (
            "https://name-5000.app.github.dev",
            "https://name-5000.app.github.dev",
        ),
        ("https://localhost:8443", "https://localhost:8443"),
    ],
)
def test_valid_base_urls(value, expected):
    assert check_base_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "survey.example.gov.uk",
        "http://survey.example.gov.uk",
        "http://127.0.0.1:5000",  # plain HTTP needs debug or testing
        "https://user:pass@survey.example.gov.uk",
        "https://survey.example.gov.uk/path",
        "https://survey.example.gov.uk?x=1",
        "https://survey.example.gov.uk#x",
        "javascript:alert(1)",
        "https://survey.example.gov.uk:notaport",
    ],
)
def test_unsafe_base_urls_are_refused(value):
    with pytest.raises(ConfigurationError) as raised:
        check_base_url(value)
    if value:
        assert "pass" not in str(raised.value)


def test_plain_http_only_for_this_computer_in_development():
    assert check_base_url("http://127.0.0.1:5000", allow_local_http=True)
    with pytest.raises(ConfigurationError):
        check_base_url("http://survey.example.test", allow_local_http=True)


# Production composition


def test_creating_the_app_connects_to_nothing(clean_environment):
    app = create_app()

    assert clean_environment == []
    assert app.test_client().get("/").status_code == 200
    # No FLASK_SECRET_KEY: sign-in fails closed with the ONS page, not a 500.
    response = app.test_client().get("/sign-in")
    assert response.status_code == 503
    assert "Service temporarily unavailable" in response.get_data(as_text=True)
    assert clean_environment == []


def test_production_identity_is_the_server_side_session(clean_environment):
    app = create_app({"SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": "s"})
    identity = app.extensions["survey_journey"].identity

    assert isinstance(identity, ServerSessionIdentity)
    assert isinstance(app.extensions["survey_journey"].draft_store, LazyDraftStore)


def test_production_without_a_session_reference_never_touches_storage(
    clean_environment,
):
    app = create_app({"SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": "s"})

    assert app.test_client().get("/questions/1").status_code == 401
    assert clean_environment == []


def test_production_session_lookup_fails_closed_without_mongodb(clean_environment):
    app = create_app({"SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": "s"})
    client = app.test_client()
    with client.session_transaction() as browser_session:
        browser_session[SESSION_KEY] = secrets.token_urlsafe(32)

    assert client.get("/questions/1").status_code == 503
    assert client.get("/").status_code == 200


def test_production_sign_in_fails_closed_without_mongodb(clean_environment, caplog):
    # Production sign-in uses Isaac's authenticate() on MONGODB_DATABASE's
    # participants collection. Without MongoDB settings it is unavailable,
    # never open, and connects to nothing.
    app = create_app({"SECRET_KEY": secrets.token_hex(32), "SURVEY_ID": "s"})
    client = app.test_client()
    code = "8YES-SZEJ-V7M9-4YSE"
    page = client.get("/sign-in")

    response = client.post(
        "/sign-in",
        data={
            "csrf_token": form_token(page),
            "participant_id": "K7QM-4XRP-9TBD",
            "access_code": code,
        },
    )

    assert response.status_code == 503
    assert (
        "Could not check a sign-in (InvitationStorageError <- ConfigurationError)"
        in caplog.text
    )
    assert code not in caplog.text
    assert clean_environment == []


def test_production_participants_come_from_the_configured_database(
    clean_environment,
):
    services = ProductionServices(create_app({"TESTING": True}), {})
    looked_up = []

    class Database:
        def __getitem__(self, name):
            looked_up.append(name)
            return FakeParticipants()

    class FakeParticipants:
        def find_one(self, query):
            return None

    services.connection.database = lambda: Database()

    assert services.invitation_verifier.verify("K7QM-4XRP-9TBD", "x") is None
    assert looked_up == ["participants"]


def test_lazy_draft_store_reports_unavailable_storage_as_draft_error():
    def build():
        raise RuntimeError("connection details")

    store = LazyDraftStore(build)
    with pytest.raises(DraftStorageError) as raised:
        store.get_answers("s", "p")
    assert "connection details" not in str(raised.value)


def test_lazy_services_retry_after_a_failure():
    attempts = []

    def build():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("first attempt fails")
        return "store"

    lazy = survey.composition.Lazy(build)
    with pytest.raises(RuntimeError):
        lazy()
    assert lazy() == "store"
    assert lazy() == "store"
    assert len(attempts) == 2


def test_in_memory_services_are_refused_outside_debug_and_testing():
    from survey.mongo_drafts import MemoryDraftStore

    with pytest.raises(RuntimeError, match="debug or testing"):
        create_app(draft_store=MemoryDraftStore(["anxiety"]))


def test_in_memory_invitations_are_refused_outside_debug_and_testing():
    from survey.invitations import MemoryParticipants, ParticipantCollectionVerifier

    verifier = ParticipantCollectionVerifier.in_memory(MemoryParticipants())
    with pytest.raises(RuntimeError):
        create_app(invitation_verifier=verifier)


def test_session_cookie_settings(clean_environment):
    app = create_app()

    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
