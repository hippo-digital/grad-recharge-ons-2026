import pytest

from survey import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "test.db").as_posix(),
            "DEV_LOGIN": True,
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()
