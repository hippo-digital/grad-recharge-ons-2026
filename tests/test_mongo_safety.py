"""Offline tests for the integration-test safety guards; no database is used."""

import pytest

from tests.mongo_safety import (
    AUTHORISED_TEST_DATABASE,
    AUTHORISED_TEST_USER,
    UnsafeTestDatabase,
    check_configuration,
    check_privileges,
    clear_test_collections,
    guarded_test_database,
)

# Fictional placeholders on the reserved .invalid domain; never real credentials.
TEST_PASSWORD = "<fictional-test-password>"
APP_PASSWORD = "<fictional-app-password>"
TEST_URI = "mongodb+srv://test-user:<fictional-test-password>@test.example.invalid/"
APP_URI = "mongodb+srv://app-user:<fictional-app-password>@app.example.invalid/"
# The redaction tests below look for these passwords; keep them in the URIs.
assert f":{TEST_PASSWORD}@" in TEST_URI and f":{APP_PASSWORD}@" in APP_URI


def valid_status(**overrides):
    auth_info = {
        "authenticatedUsers": [{"user": AUTHORISED_TEST_USER, "db": "admin"}],
        "authenticatedUserRoles": [
            {"role": "readWrite", "db": AUTHORISED_TEST_DATABASE}
        ],
        "authenticatedUserPrivileges": [
            {
                "resource": {"db": AUTHORISED_TEST_DATABASE, "collection": ""},
                "actions": ["find", "insert", "update", "createIndex"],
            },
            {
                "resource": {"db": AUTHORISED_TEST_DATABASE, "collection": "system.js"},
                "actions": ["find"],
            },
        ],
    }
    auth_info.update(overrides)
    return {"authInfo": auth_info, "ok": 1.0}


class FakeDatabase:
    def __init__(self, name, calls, collections):
        self.name = name
        self.calls = calls
        self.collections = set(collections)
        self.status = valid_status()

    def command(self, name, **kwargs):
        self.calls.append(("command", name, kwargs))
        return self.status

    def list_collection_names(self):
        self.calls.append(("list_collection_names",))
        return sorted(self.collections)

    def drop_collection(self, name):
        self.calls.append(("drop_collection", name))
        self.collections.discard(name)

    def __getattr__(self, name):
        # Any other database operation (for example drop or create_collection)
        # is recorded so that tests can show it never happens.
        def operation(*args, **kwargs):
            self.calls.append((name, args))

        return operation


class FakeClient:
    def __init__(self, collections=(), status=None):
        self.calls = []
        self.databases = {}
        self.collections = collections
        self.status = status

    def factory(self, uri, **kwargs):
        self.calls.append(("connect", kwargs))
        return self

    def __getitem__(self, name):
        if name not in self.databases:
            database = FakeDatabase(name, self.calls, self.collections)
            if self.status is not None:
                database.status = self.status
            self.databases[name] = database
        return self.databases[name]

    def drop_database(self, name):
        self.calls.append(("drop_database", name))

    def close(self):
        self.calls.append(("close",))


def operations(client):
    return [call[0] for call in client.calls]


# Configuration


def test_unconfigured_returns_none_so_tests_skip():
    assert check_configuration({}) is None


def test_valid_configuration():
    environ = {
        "SURVEY_TEST_MONGODB_URI": TEST_URI,
        "SURVEY_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE,
        "MONGODB_URI": APP_URI,
        "MONGODB_DATABASE": "ons_wellbeing_survey",
    }
    assert check_configuration(environ) == (TEST_URI, AUTHORISED_TEST_DATABASE)


@pytest.mark.parametrize(
    "environ",
    [
        {"SURVEY_TEST_MONGODB_URI": TEST_URI},
        {"SURVEY_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE},
    ],
)
def test_partial_configuration_is_refused(environ):
    with pytest.raises(UnsafeTestDatabase, match="Set both"):
        check_configuration(environ)


@pytest.mark.parametrize(
    "name",
    [
        "ons_wellbeing_survey",
        "survey_state_test",
        "survey_state_test_kristina_old",
        "survey_state_test_farah",
        "Survey_State_Test_Kristina",
        " survey_state_test_kristina",
        "admin",
    ],
)
def test_database_name_must_be_exactly_authorised(name):
    environ = {
        "SURVEY_TEST_MONGODB_URI": TEST_URI,
        "SURVEY_TEST_MONGODB_DATABASE": name,
    }
    with pytest.raises(UnsafeTestDatabase, match="must be exactly"):
        check_configuration(environ)


def test_application_database_name_is_refused():
    environ = {
        "SURVEY_TEST_MONGODB_URI": TEST_URI,
        "SURVEY_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE,
        "MONGODB_DATABASE": AUTHORISED_TEST_DATABASE,
    }
    with pytest.raises(UnsafeTestDatabase, match="shared database"):
        check_configuration(environ)


def test_application_uri_is_refused_without_revealing_it():
    environ = {
        "SURVEY_TEST_MONGODB_URI": APP_URI,
        "SURVEY_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE,
        "MONGODB_URI": APP_URI,
    }
    with pytest.raises(UnsafeTestDatabase) as error:
        check_configuration(environ)
    assert APP_PASSWORD not in str(error.value)
    assert APP_URI not in str(error.value)


# Privileges


def test_authorised_user_with_read_write_only_is_accepted():
    check_privileges(valid_status())


@pytest.mark.parametrize(
    "users",
    [
        [],
        [{"user": "survey-state-tests", "db": "admin"}],
        [{"user": "ons-app", "db": "admin"}],
        [
            {"user": AUTHORISED_TEST_USER, "db": "admin"},
            {"user": "ons-app", "db": "admin"},
        ],
    ],
)
def test_other_users_are_refused(users):
    with pytest.raises(UnsafeTestDatabase, match="Connected as"):
        check_privileges(valid_status(authenticatedUsers=users))


@pytest.mark.parametrize(
    "role",
    [
        {"role": "readWrite", "db": "ons_wellbeing_survey"},
        {"role": "read", "db": "ons_wellbeing_survey"},
        {"role": "readWriteAnyDatabase", "db": "admin"},
        {"role": "atlasAdmin", "db": "admin"},
        {"role": "dbAdmin", "db": AUTHORISED_TEST_DATABASE},
        {"role": "dbOwner", "db": AUTHORISED_TEST_DATABASE},
        {"role": "survey-custom-role", "db": "admin"},
    ],
)
def test_broader_or_other_roles_are_refused(role):
    roles = [{"role": "readWrite", "db": AUTHORISED_TEST_DATABASE}, role]
    with pytest.raises(UnsafeTestDatabase, match="Refusing role"):
        check_privileges(valid_status(authenticatedUserRoles=roles))


def test_user_without_roles_is_refused():
    with pytest.raises(UnsafeTestDatabase, match="no roles"):
        check_privileges(valid_status(authenticatedUserRoles=[]))


@pytest.mark.parametrize(
    "resource",
    [
        {"db": "ons_wellbeing_survey", "collection": ""},
        {"db": "", "collection": ""},
        {"cluster": True},
        {"anyResource": True},
        {},
    ],
)
def test_privileges_outside_test_database_are_refused(resource):
    privileges = valid_status()["authInfo"]["authenticatedUserPrivileges"] + [
        {"resource": resource, "actions": ["dropDatabase"]}
    ]
    with pytest.raises(UnsafeTestDatabase, match="outside"):
        check_privileges(valid_status(authenticatedUserPrivileges=privileges))


@pytest.mark.parametrize("privileges", [None, []])
def test_missing_privileges_are_refused(privileges):
    with pytest.raises(UnsafeTestDatabase, match="privileges"):
        check_privileges(valid_status(authenticatedUserPrivileges=privileges))


def test_all_refused_roles_and_privileges_are_reported_together():
    status = valid_status(
        authenticatedUserRoles=[
            {"role": "readWriteAnyDatabase", "db": "admin"},
            {"role": "readWrite", "db": AUTHORISED_TEST_DATABASE},
            {"role": "readWrite", "db": "ons_wellbeing_survey"},
        ],
        authenticatedUserPrivileges=[
            {"resource": {"db": AUTHORISED_TEST_DATABASE, "collection": ""}},
            {"resource": {"db": "", "collection": ""}, "actions": ["dropDatabase"]},
            {"resource": {"db": "", "collection": ""}, "actions": ["find"]},
            {"resource": {"cluster": True}, "actions": ["listDatabases"]},
        ],
    )

    with pytest.raises(UnsafeTestDatabase) as error:
        check_privileges(status)

    message = str(error.value)
    assert (
        "Refusing roles: readWrite on ons_wellbeing_survey, "
        "readWriteAnyDatabase on admin." in message
    )
    assert f"readWrite on {AUTHORISED_TEST_DATABASE} is allowed" in message
    assert "{'collection': '', 'db': ''}" in message
    assert "{'cluster': True}" in message
    assert message.count("{'collection': '', 'db': ''}") == 1
    assert f"'db': '{AUTHORISED_TEST_DATABASE}'" not in message


def test_missing_roles_and_privileges_are_reported_together():
    status = valid_status(authenticatedUserRoles=[], authenticatedUserPrivileges=[])

    with pytest.raises(UnsafeTestDatabase) as error:
        check_privileges(status)

    assert "no roles" in str(error.value)
    assert "Could not read the test user's privileges" in str(error.value)


def test_wrong_user_is_reported_before_roles():
    status = valid_status(
        authenticatedUsers=[{"user": "ons-app", "db": "admin"}],
        authenticatedUserRoles=[{"role": "atlasAdmin", "db": "admin"}],
    )

    with pytest.raises(UnsafeTestDatabase, match="Connected as") as error:
        check_privileges(status)

    assert "atlasAdmin" not in str(error.value)


def test_guard_error_reports_every_problem_without_credentials():
    status = valid_status(
        authenticatedUserRoles=[
            {"role": "readWriteAnyDatabase", "db": "admin"},
            {"role": "dbAdmin", "db": AUTHORISED_TEST_DATABASE},
        ]
    )
    client = FakeClient(collections={"survey_states"}, status=status)

    with pytest.raises(UnsafeTestDatabase) as error:
        with guarded_test_database(TEST_URI, AUTHORISED_TEST_DATABASE, client.factory):
            pytest.fail("the test body must not run")

    message = str(error.value)
    assert "readWriteAnyDatabase on admin" in message
    assert f"dbAdmin on {AUTHORISED_TEST_DATABASE}" in message
    assert TEST_PASSWORD not in message
    assert TEST_URI not in message
    assert operations(client) == ["connect", "command", "close"]


def test_missing_auth_info_is_refused():
    with pytest.raises(UnsafeTestDatabase):
        check_privileges({"ok": 1.0})


# Cleanup


@pytest.mark.parametrize(
    "collections",
    [set(), {"survey_states"}, {"survey_states", "survey_submissions"}],
)
def test_cleanup_drops_only_survey_state_collections(collections):
    calls = []
    database = FakeDatabase(AUTHORISED_TEST_DATABASE, calls, collections)

    clear_test_collections(database)

    dropped = [call[1] for call in calls if call[0] == "drop_collection"]
    assert dropped == sorted(collections)
    assert database.collections == set()


@pytest.mark.parametrize(
    "collections",
    [{"participants"}, {"survey_states", "magic_links"}, {"system.views"}],
)
def test_cleanup_refuses_unexpected_collections_without_dropping(collections):
    calls = []
    database = FakeDatabase(AUTHORISED_TEST_DATABASE, calls, collections)

    with pytest.raises(UnsafeTestDatabase, match="unexpected collections"):
        clear_test_collections(database)

    assert [call[0] for call in calls] == ["list_collection_names"]
    assert database.collections == set(collections)


@pytest.mark.parametrize("name", ["ons_wellbeing_survey", "survey_state_test"])
def test_cleanup_refuses_other_databases_before_listing(name):
    calls = []
    database = FakeDatabase(name, calls, {"survey_states"})

    with pytest.raises(UnsafeTestDatabase, match="Refusing to clear"):
        clear_test_collections(database)

    assert calls == []


# Guarded setup and teardown


def test_guard_verifies_before_any_write_and_cleans_up():
    client = FakeClient(collections={"survey_states", "survey_submissions"})

    with guarded_test_database(TEST_URI, AUTHORISED_TEST_DATABASE, client.factory):
        setup = operations(client)

    assert setup == [
        "connect",
        "command",
        "list_collection_names",
        "drop_collection",
        "drop_collection",
    ]
    assert client.calls[1] == ("command", "connectionStatus", {"showPrivileges": True})
    assert operations(client) == setup + ["list_collection_names", "close"]
    assert "drop_database" not in operations(client)


def test_guard_writes_nothing_when_privileges_are_refused():
    status = valid_status(
        authenticatedUserRoles=[{"role": "readWriteAnyDatabase", "db": "admin"}]
    )
    client = FakeClient(collections={"survey_states"}, status=status)

    with pytest.raises(UnsafeTestDatabase):
        with guarded_test_database(TEST_URI, AUTHORISED_TEST_DATABASE, client.factory):
            pytest.fail("the test body must not run")

    assert operations(client) == ["connect", "command", "close"]


def test_guard_writes_nothing_when_unexpected_collections_exist():
    client = FakeClient(collections={"survey_states", "participants"})

    with pytest.raises(UnsafeTestDatabase):
        with guarded_test_database(TEST_URI, AUTHORISED_TEST_DATABASE, client.factory):
            pytest.fail("the test body must not run")

    assert operations(client) == [
        "connect",
        "command",
        "list_collection_names",
        "close",
    ]


def test_guard_cleans_up_and_closes_when_test_fails():
    client = FakeClient()

    with pytest.raises(AssertionError):
        with guarded_test_database(TEST_URI, AUTHORISED_TEST_DATABASE, client.factory):
            client.calls.clear()
            raise AssertionError("test failed")

    assert operations(client) == ["list_collection_names", "close"]


def test_guard_uses_short_server_selection_timeout():
    client = FakeClient()
    with guarded_test_database(TEST_URI, AUTHORISED_TEST_DATABASE, client.factory):
        pass
    assert client.calls[0] == ("connect", {"serverSelectionTimeoutMS": 5000})


# Fixture wiring

WIRING_TEST = """
from tests.test_mongo_integration import mongo_store  # noqa: F401


def test_uses_fixture(mongo_store):
    raise AssertionError("must not run")
"""


@pytest.fixture
def wiring(pytester, monkeypatch):
    for name in (
        "SURVEY_TEST_MONGODB_URI",
        "SURVEY_TEST_MONGODB_DATABASE",
        "MONGODB_URI",
        "MONGODB_DATABASE",
    ):
        monkeypatch.delenv(name, raising=False)
    pytester.makepyfile(test_wiring=WIRING_TEST)
    return pytester


def test_integration_fixture_skips_without_configuration(wiring):
    result = wiring.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(skipped=1)


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        (
            {
                "SURVEY_TEST_MONGODB_URI": TEST_URI,
                "SURVEY_TEST_MONGODB_DATABASE": "ons_wellbeing_survey",
            },
            "must be exactly",
        ),
        ({"SURVEY_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE}, "Set both"),
        ({"SURVEY_TEST_MONGODB_URI": TEST_URI}, "Set both"),
        (
            {
                "SURVEY_TEST_MONGODB_URI": TEST_URI,
                "SURVEY_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE,
                "MONGODB_URI": TEST_URI,
            },
            "must not be the application MONGODB_URI",
        ),
    ],
)
def test_integration_fixture_errors_on_unsafe_configuration(
    wiring, monkeypatch, environ, message
):
    for name, value in environ.items():
        monkeypatch.setenv(name, value)

    result = wiring.runpytest_inprocess("-p", "no:cacheprovider")

    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines([f"*{message}*"])
    assert TEST_PASSWORD not in result.stdout.str()
