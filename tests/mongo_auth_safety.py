"""Safety guards for the real MongoDB tests of sessions, drafts and sign-in.

Separate from tests/mongo_safety.py, which is unchanged: that guard allows
only the two survey-state collections in survey_state_test_kristina. These
tests need other collections, so they use their own database and user,
which must be created and authorised separately before the tests can run.

The checks are the same: both variables set, the exact database name, never
the shared database or application URI, the read-only connectionStatus
command showing only the authorised user with readWrite on this database,
and cleanup that drops only the expected collections, never a database.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from pymongo import MongoClient

from tests.mongo_safety import SHARED_DATABASE, UnsafeTestDatabase

AUTHORISED_TEST_DATABASE = "magic_link_test_kristina"
AUTHORISED_TEST_USER = "magic-link-tests-kristina"
TEST_COLLECTIONS = frozenset(
    {"participant_sessions", "survey_drafts", "magic_link_tokens", "participants"}
)
URI_VARIABLE = "MAGIC_LINK_TEST_MONGODB_URI"
DATABASE_VARIABLE = "MAGIC_LINK_TEST_MONGODB_DATABASE"


def check_configuration(environ: Mapping[str, str]) -> tuple[str, str] | None:
    uri = environ.get(URI_VARIABLE)
    name = environ.get(DATABASE_VARIABLE)
    if not uri and not name:
        return None
    if not uri or not name:
        raise UnsafeTestDatabase(f"Set both {URI_VARIABLE} and {DATABASE_VARIABLE}")
    if name != AUTHORISED_TEST_DATABASE:
        raise UnsafeTestDatabase(
            f"{DATABASE_VARIABLE} must be exactly {AUTHORISED_TEST_DATABASE}"
        )
    if name in (SHARED_DATABASE, environ.get("MONGODB_DATABASE")):
        raise UnsafeTestDatabase("The test database must not be the shared database")
    if uri in (environ.get("MONGODB_URI"), environ.get("SURVEY_TEST_MONGODB_URI")):
        raise UnsafeTestDatabase(f"{URI_VARIABLE} must be its own test connection")
    return uri, name


def check_privileges(status: Mapping) -> None:
    auth_info = status.get("authInfo") or {}
    users = [user.get("user") for user in auth_info.get("authenticatedUsers") or []]
    if users != [AUTHORISED_TEST_USER]:
        raise UnsafeTestDatabase(
            f"Connected as {users or 'no user'}, not {AUTHORISED_TEST_USER}"
        )
    problems = []
    roles = auth_info.get("authenticatedUserRoles") or []
    if not roles:
        problems.append("The test user has no roles")
    refused = sorted(
        f"{role.get('role')} on {role.get('db')}"
        for role in roles
        if role.get("db") != AUTHORISED_TEST_DATABASE or role.get("role") != "readWrite"
    )
    if refused:
        problems.append(f"Refusing roles: {', '.join(refused)}")
    privileges = auth_info.get("authenticatedUserPrivileges")
    if not privileges:
        problems.append("Could not read the test user's privileges")
    outside = sorted(
        str(dict(sorted((p.get("resource") or {}).items())))
        for p in privileges or []
        if (p.get("resource") or {}).get("db") != AUTHORISED_TEST_DATABASE
    )
    if outside:
        problems.append(f"Refusing privileges outside {AUTHORISED_TEST_DATABASE}")
    if problems:
        raise UnsafeTestDatabase(". ".join(problems))


def clear_test_collections(database) -> None:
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
def guarded_test_database(uri: str, name: str, client_factory=MongoClient) -> Iterator:
    client = client_factory(uri, serverSelectionTimeoutMS=5000)
    try:
        status = client[AUTHORISED_TEST_DATABASE].command(
            "connectionStatus", showPrivileges=True
        )
        check_privileges(status)
        database = client[name]
        clear_test_collections(database)
        try:
            yield database
        finally:
            clear_test_collections(database)
    finally:
        client.close()
