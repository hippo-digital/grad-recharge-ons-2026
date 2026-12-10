"""The guards for the pending sign-in MongoDB tests, using fakes only."""

import pytest

from tests.mongo_auth_safety import (
    AUTHORISED_TEST_DATABASE,
    AUTHORISED_TEST_USER,
    check_configuration,
    check_privileges,
    clear_test_collections,
)
from tests.mongo_safety import AUTHORISED_TEST_DATABASE as SURVEY_STATE_TEST_DATABASE
from tests.mongo_safety import TEST_COLLECTIONS as SURVEY_STATE_COLLECTIONS
from tests.mongo_safety import UnsafeTestDatabase

URI = "mongodb+srv://magic-link-tests-kristina:<fictional>@cluster.example.invalid/"


def test_existing_survey_state_guard_is_unchanged():
    assert SURVEY_STATE_TEST_DATABASE == "survey_state_test_kristina"
    assert SURVEY_STATE_COLLECTIONS == {"survey_states", "survey_submissions"}


def test_unconfigured_skips():
    assert check_configuration({}) is None


@pytest.mark.parametrize(
    "environ",
    [
        {"MAGIC_LINK_TEST_MONGODB_URI": URI},
        {"MAGIC_LINK_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE},
        {
            "MAGIC_LINK_TEST_MONGODB_URI": URI,
            "MAGIC_LINK_TEST_MONGODB_DATABASE": "ons_wellbeing_survey",
        },
        {
            "MAGIC_LINK_TEST_MONGODB_URI": URI,
            "MAGIC_LINK_TEST_MONGODB_DATABASE": "survey_state_test_kristina",
        },
        {
            "MAGIC_LINK_TEST_MONGODB_URI": URI,
            "MAGIC_LINK_TEST_MONGODB_DATABASE": AUTHORISED_TEST_DATABASE,
            "MONGODB_URI": URI,
        },
    ],
)
def test_unsafe_configuration_is_refused_without_quoting_the_uri(environ):
    with pytest.raises(UnsafeTestDatabase) as raised:
        check_configuration(environ)
    assert "fictional" not in str(raised.value)


def status(user=AUTHORISED_TEST_USER, roles=None, privileges=None):
    return {
        "authInfo": {
            "authenticatedUsers": [{"user": user}],
            "authenticatedUserRoles": roles
            or [{"role": "readWrite", "db": AUTHORISED_TEST_DATABASE}],
            "authenticatedUserPrivileges": privileges
            or [{"resource": {"db": AUTHORISED_TEST_DATABASE, "collection": ""}}],
        }
    }


def test_authorised_user_passes():
    check_privileges(status())


@pytest.mark.parametrize(
    "bad",
    [
        status(user="survey-state-tests-kristina"),
        status(roles=[{"role": "readWriteAnyDatabase", "db": "admin"}]),
        status(privileges=[{"resource": {"db": "ons_wellbeing_survey"}}]),
        status(privileges=[{"resource": {"cluster": True}}]),
    ],
)
def test_broader_privileges_are_refused(bad):
    with pytest.raises(UnsafeTestDatabase):
        check_privileges(bad)


class FakeDatabase:
    def __init__(self, name, collections):
        self.name = name
        self.collections = set(collections)
        self.dropped = []

    def list_collection_names(self):
        return sorted(self.collections)

    def drop_collection(self, name):
        self.dropped.append(name)


def test_cleanup_refuses_other_databases_and_unexpected_collections():
    with pytest.raises(UnsafeTestDatabase):
        clear_test_collections(FakeDatabase("ons_wellbeing_survey", []))
    database = FakeDatabase(AUTHORISED_TEST_DATABASE, ["survey_drafts", "other"])
    with pytest.raises(UnsafeTestDatabase):
        clear_test_collections(database)
    assert database.dropped == []
