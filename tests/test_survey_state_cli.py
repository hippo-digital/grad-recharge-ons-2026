from unittest.mock import create_autospec

import pytest

from survey.mongo_survey_state import MongoSurveyStateStore
from survey.survey_state import SurveyStorageError


@pytest.fixture
def store(monkeypatch):
    store = create_autospec(MongoSurveyStateStore, instance=True)
    monkeypatch.setattr(
        "survey.survey_state_cli.create_mongo_store_from_env", lambda: store
    )
    return store


@pytest.mark.parametrize(("state", "is_open"), [("open", True), ("closed", False)])
def test_cli_sets_requested_state(app, store, state, is_open):
    result = app.test_cli_runner().invoke(args=["survey-state", "set", "survey", state])

    assert result.exit_code == 0
    assert f"Survey state set to {state}." in result.output
    store.set_open.assert_called_once_with("survey", is_open)
    store.close.assert_called_once_with()


def test_cli_close_open_close_sequence(app, store):
    runner = app.test_cli_runner()
    for state in ["closed", "open", "closed"]:
        assert (
            runner.invoke(args=["survey-state", "set", "wellbeing", state]).exit_code
            == 0
        )

    assert [c.args for c in store.set_open.call_args_list] == [
        ("wellbeing", False),
        ("wellbeing", True),
        ("wellbeing", False),
    ]
    assert store.close.call_count == 3


@pytest.mark.parametrize("state", ["OPEN", "reopen", "true", ""])
def test_cli_rejects_unknown_state_without_connecting(app, monkeypatch, state):
    def fail():
        raise AssertionError("the store must not be created")

    monkeypatch.setattr("survey.survey_state_cli.create_mongo_store_from_env", fail)

    result = app.test_cli_runner().invoke(args=["survey-state", "set", "survey", state])

    assert result.exit_code == 2
    assert "Invalid value" in result.output


def test_cli_reports_missing_configuration(app, monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("MONGODB_DATABASE", raising=False)

    result = app.test_cli_runner().invoke(
        args=["survey-state", "set", "survey", "open"]
    )

    assert result.exit_code == 1
    assert "MONGODB_URI" in result.output
    assert "MONGODB_DATABASE" in result.output
    assert "Survey state set" not in result.output


def test_cli_reports_store_construction_failure(app, monkeypatch):
    def fail():
        raise SurveyStorageError("Could not ensure submission uniqueness")

    monkeypatch.setattr("survey.survey_state_cli.create_mongo_store_from_env", fail)

    result = app.test_cli_runner().invoke(
        args=["survey-state", "set", "survey", "closed"]
    )

    assert result.exit_code == 1
    assert "Could not ensure submission uniqueness" in result.output
    assert "Survey state set" not in result.output


def test_cli_does_not_report_success_after_storage_error(app, store):
    store.set_open.side_effect = SurveyStorageError("unavailable")

    result = app.test_cli_runner().invoke(
        args=["survey-state", "set", "survey", "closed"]
    )

    assert result.exit_code == 1
    assert "Survey state set" not in result.output
    store.close.assert_called_once_with()
