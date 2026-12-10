import os

# survey.database needs a connection string when it is imported. Tests use a
# local one that is never contacted, so they never touch the real database.
os.environ["MONGODB_URI"] = "mongodb://localhost:27017"

import pytest

from survey import create_app


@pytest.fixture
def app():
    return create_app({"TESTING": True, "SECRET_KEY": "test-secret-key"})


@pytest.fixture
def client(app):
    return app.test_client()
