from unittest.mock import MagicMock, Mock

import pytest
from pymongo.errors import DuplicateKeyError, OperationFailure

from survey.mongo_survey_state import MongoSurveyStateStore, create_mongo_store_from_env
from survey.survey_state import SurveyOutcome, SurveyStorageError


@pytest.fixture
def mongo_double():
    database = MagicMock()
    database.with_options.return_value = database
    surveys = MagicMock(name="survey_states")
    submissions = MagicMock(name="survey_submissions")
    database.__getitem__.side_effect = {
        "survey_states": surveys,
        "survey_submissions": submissions,
    }.__getitem__
    surveys.update_one.return_value.matched_count = 1
    surveys.find_one.return_value = {"_id": "survey", "is_open": True}
    submissions.find_one.return_value = None
    session = database.client.start_session.return_value.__enter__.return_value
    session.with_transaction.side_effect = lambda callback, **kwargs: callback(session)
    store = MongoSurveyStateStore(database)
    return store, database, surveys, submissions, session


def test_unique_index_and_atomic_submission(mongo_double):
    store, _, surveys, submissions, session = mongo_double
    submissions.create_index.assert_called_once_with(
        [("survey_id", 1), ("participant_id", 1)],
        unique=True,
        name="survey_participant_unique",
    )

    outcome = store.submit_final_answers("survey", "participant", {"q": 1})

    assert outcome is SurveyOutcome.SUBMITTED
    surveys.update_one.assert_called_once_with(
        {"_id": "survey"}, {"$inc": {"write_version": 1}}, session=session
    )
    saved = submissions.insert_one.call_args.args[0]
    assert saved["survey_id"] == "survey"
    assert saved["participant_id"] == "participant"
    assert saved["answers"] == {"q": 1}
    assert saved["submitted_at"].tzinfo is not None
    assert submissions.insert_one.call_args.kwargs["session"] is session
    session.with_transaction.assert_called_once()


@pytest.mark.parametrize(
    ("completed", "open", "expected"),
    [
        (True, False, SurveyOutcome.COMPLETED),
        (True, True, SurveyOutcome.COMPLETED),
        (False, False, SurveyOutcome.CLOSED),
    ],
)
def test_submission_never_overwrites_or_inserts_when_ineligible(
    mongo_double, completed, open, expected
):
    store, _, surveys, submissions, _ = mongo_double
    submissions.find_one.return_value = {"_id": 1} if completed else None
    surveys.find_one.return_value = {"is_open": open}

    assert store.submit_final_answers("survey", "participant", {"q": 2}) is expected
    submissions.insert_one.assert_not_called()
    submissions.update_one.assert_not_called()
    submissions.replace_one.assert_not_called()
    submissions.delete_one.assert_not_called()


def test_successful_submission_only_inserts(mongo_double):
    store, _, _, submissions, _ = mongo_double

    store.submit_final_answers("survey", "participant", {"q": 1})

    submissions.insert_one.assert_called_once()
    submissions.update_one.assert_not_called()
    submissions.update_many.assert_not_called()
    submissions.replace_one.assert_not_called()
    submissions.find_one_and_update.assert_not_called()
    submissions.find_one_and_replace.assert_not_called()
    submissions.delete_one.assert_not_called()
    submissions.delete_many.assert_not_called()


def test_submission_reads_state_inside_transaction(mongo_double):
    store, _, surveys, submissions, session = mongo_double

    store.submit_final_answers("survey", "participant", {"q": 1})

    submissions.find_one.assert_called_once_with(
        {"survey_id": "survey", "participant_id": "participant"},
        projection={"_id": 1},
        session=session,
    )
    surveys.find_one.assert_called_once_with({"_id": "survey"}, session=session)


def test_duplicate_submission_is_completed_on_second_attempt(mongo_double):
    store, _, _, submissions, _ = mongo_double
    first = store.submit_final_answers("survey", "participant", {"q": "first"})
    submissions.find_one.return_value = {"_id": "existing"}

    second = store.submit_final_answers("survey", "participant", {"q": "second"})

    assert (first, second) == (SurveyOutcome.SUBMITTED, SurveyOutcome.COMPLETED)
    submissions.insert_one.assert_called_once()
    assert submissions.insert_one.call_args.args[0]["answers"] == {"q": "first"}


def test_unique_index_rejection_is_not_reported_as_submitted(mongo_double):
    store, _, _, submissions, _ = mongo_double
    submissions.insert_one.side_effect = DuplicateKeyError("duplicate key")

    with pytest.raises(SurveyStorageError):
        store.submit_final_answers("survey", "participant", {"q": 1})


@pytest.mark.parametrize("state", [None, {"_id": "survey"}, {"is_open": "yes"}])
def test_missing_or_invalid_state_inside_transaction_does_not_submit(
    mongo_double, state
):
    store, _, surveys, submissions, _ = mongo_double
    surveys.find_one.return_value = state

    with pytest.raises(SurveyStorageError, match="missing or invalid"):
        store.submit_final_answers("survey", "participant", {"q": 1})
    submissions.insert_one.assert_not_called()


def test_closure_writes_guarded_state_document(mongo_double):
    store, _, surveys, _, _ = mongo_double
    store.set_open("survey", False)
    surveys.update_one.assert_called_once_with(
        {"_id": "survey"},
        {"$set": {"is_open": False}, "$setOnInsert": {"write_version": 0}},
        upsert=True,
    )


def test_missing_survey_fails_safely(mongo_double):
    store, _, surveys, submissions, _ = mongo_double
    surveys.update_one.return_value.matched_count = 0
    with pytest.raises(SurveyStorageError, match="missing"):
        store.submit_final_answers("survey", "participant", {})
    submissions.insert_one.assert_not_called()


def test_transaction_failure_has_unknown_outcome(mongo_double):
    store, _, _, _, session = mongo_double
    session.with_transaction.side_effect = OperationFailure("transaction unavailable")
    with pytest.raises(SurveyStorageError, match="whether the submission committed"):
        store.submit_final_answers("survey", "participant", {})


def test_missing_configuration_is_explicit(monkeypatch):
    monkeypatch.delenv("SURVEY_MONGODB_URI", raising=False)
    monkeypatch.delenv("SURVEY_MONGODB_DATABASE", raising=False)
    with pytest.raises(SurveyStorageError, match="SURVEY_MONGODB_URI"):
        create_mongo_store_from_env()


def test_cli_sets_state_and_closes_client(app, monkeypatch):
    store = Mock()
    monkeypatch.setattr(
        "survey.survey_state_cli.create_mongo_store_from_env", lambda: store
    )
    result = app.test_cli_runner().invoke(
        args=["survey-state", "set", "survey", "closed"]
    )
    assert result.exit_code == 0
    store.set_open.assert_called_once_with("survey", False)
    store.close.assert_called_once()


def test_cli_reports_storage_error(app, monkeypatch):
    store = Mock()
    store.set_open.side_effect = SurveyStorageError("unavailable")
    monkeypatch.setattr(
        "survey.survey_state_cli.create_mongo_store_from_env", lambda: store
    )
    result = app.test_cli_runner().invoke(
        args=["survey-state", "set", "survey", "open"]
    )
    assert result.exit_code != 0
    assert "unavailable" in result.output
    store.close.assert_called_once()
