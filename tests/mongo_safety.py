"""Safety guards for the real MongoDB integration tests.

The integration tests may only use one authorised test database through one
authorised test user. Before any write, the guards check the configuration and
the connected user's roles and privileges. Cleanup drops only the two survey
state collections, never a database.
"""

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager

from pymongo import MongoClient

AUTHORISED_TEST_DATABASE = "survey_state_test_kristina"
AUTHORISED_TEST_USER = "survey-state-tests-kristina"
SHARED_DATABASE = "ons_wellbeing_survey"
TEST_COLLECTIONS = frozenset({"survey_states", "survey_submissions"})
ALLOWED_ROLES = frozenset({"readWrite"})


class UnsafeTestDatabase(Exception):
    """The integration tests must not run against this configuration."""


def check_configuration(environ: Mapping[str, str]) -> tuple[str, str] | None:
    """Return (uri, database name), or None when the tests are not configured.

    Error messages never include the connection URI.
    """
    uri = environ.get("SURVEY_TEST_MONGODB_URI")
    name = environ.get("SURVEY_TEST_MONGODB_DATABASE")
    if not uri and not name:
        return None
    if not uri or not name:
        raise UnsafeTestDatabase(
            "Set both SURVEY_TEST_MONGODB_URI and SURVEY_TEST_MONGODB_DATABASE"
        )
    if name != AUTHORISED_TEST_DATABASE:
        raise UnsafeTestDatabase(
            f"SURVEY_TEST_MONGODB_DATABASE must be exactly {AUTHORISED_TEST_DATABASE}"
        )
    if name in (SHARED_DATABASE, environ.get("MONGODB_DATABASE")):
        raise UnsafeTestDatabase("The test database must not be the shared database")
    if uri == environ.get("MONGODB_URI"):
        raise UnsafeTestDatabase(
            "SURVEY_TEST_MONGODB_URI must not be the application MONGODB_URI"
        )
    return uri, name


def check_privileges(status: Mapping) -> None:
    """Refuse any user other than the authorised one, or broader privileges."""
    auth_info = status.get("authInfo") or {}

    users = [user.get("user") for user in auth_info.get("authenticatedUsers") or []]
    if users != [AUTHORISED_TEST_USER]:
        raise UnsafeTestDatabase(
            f"Connected as {users or 'no user'}, not {AUTHORISED_TEST_USER}"
        )

    # Collect every problem so one run reports everything to fix. The messages
    # contain only role names, database names and resources, never credentials.
    problems = []

    roles = auth_info.get("authenticatedUserRoles") or []
    if not roles:
        problems.append("The test user has no roles")
    refused_roles = sorted(
        {
            f"{role.get('role')} on {role.get('db')}"
            for role in roles
            if role.get("db") != AUTHORISED_TEST_DATABASE
            or role.get("role") not in ALLOWED_ROLES
        }
    )
    if refused_roles:
        problems.append(
            f"Refusing roles: {', '.join(refused_roles)}. Only readWrite on "
            f"{AUTHORISED_TEST_DATABASE} is allowed"
        )

    privileges = auth_info.get("authenticatedUserPrivileges")
    if not privileges:
        problems.append("Could not read the test user's privileges")
    # Cluster, anyResource and "" (any database) resources have no or an empty
    # "db", so they are refused here too.
    refused_resources = sorted(
        {
            str(dict(sorted((privilege.get("resource") or {}).items())))
            for privilege in privileges or []
            if (privilege.get("resource") or {}).get("db") != AUTHORISED_TEST_DATABASE
        }
    )
    if refused_resources:
        problems.append(
            f"Refusing privileges outside {AUTHORISED_TEST_DATABASE}: "
            f"{'; '.join(refused_resources)}"
        )

    if problems:
        raise UnsafeTestDatabase(". ".join(problems))


def verify_authorised_user(client: MongoClient) -> None:
    """Run the read-only connectionStatus command and check its result."""
    status = client[AUTHORISED_TEST_DATABASE].command(
        "connectionStatus", showPrivileges=True
    )
    check_privileges(status)


def clear_test_collections(database) -> None:
    """Drop the survey state collections, refusing anything unexpected."""
    if database.name != AUTHORISED_TEST_DATABASE:
        raise UnsafeTestDatabase(f"Refusing to clear {database.name}")
    names = set(database.list_collection_names())
    unexpected = names - TEST_COLLECTIONS
    if unexpected:
        raise UnsafeTestDatabase(
            f"Refusing to clear {database.name}: unexpected collections "
            f"{sorted(unexpected)}"
        )
    for name in sorted(names):
        database.drop_collection(name)


@contextmanager
def guarded_test_database(
    uri: str, name: str, client_factory: Callable[..., MongoClient] = MongoClient
) -> Iterator:
    """Yield the authorised test database, verified and empty.

    Verification runs before any write or cleanup. If it fails, nothing is
    dropped. Teardown clears the collections again and closes the client.
    """
    client = client_factory(uri, serverSelectionTimeoutMS=5000)
    try:
        verify_authorised_user(client)
        database = client[name]
        clear_test_collections(database)
        try:
            yield database
        finally:
            clear_test_collections(database)
    finally:
        client.close()
