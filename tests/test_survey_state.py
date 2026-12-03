import logging
from unittest.mock import create_autospec

import pytest
from flask import render_template

from survey.survey_state import (
    SurveyOutcome,
    SurveyStateService,
    SurveyStateStore,
    SurveyStorageError,
)


@pytest.mark.parametrize(
    ("completed", "open", "expected"),
    [
        (False, True, SurveyOutcome.ELIGIBLE),
        (False, False, SurveyOutcome.CLOSED),
        (True, True, SurveyOutcome.COMPLETED),
        (True, False, SurveyOutcome.COMPLETED),
    ],
)
def test_status_gives_completed_precedence(completed, open, expected):
    store = create_autospec(SurveyStateStore, instance=True)
    store.is_completed.return_value = completed
    store.is_open.return_value = open

    result = SurveyStateService(store).get_status("survey", "participant")

    assert result is expected
    store.is_completed.assert_called_once_with("survey", "participant")
    if completed:
        store.is_open.assert_not_called()
    else:
        store.is_open.assert_called_once_with("survey")


@pytest.mark.parametrize("operation", ["is_completed", "is_open"])
def test_status_storage_failure_is_not_eligible(operation, caplog):
    store = create_autospec(SurveyStateStore, instance=True)
    store.is_completed.return_value = False
    getattr(store, operation).side_effect = SurveyStorageError("unavailable")

    with caplog.at_level(logging.ERROR):
        result = SurveyStateService(store).get_status("survey", "participant")

    assert result is SurveyOutcome.STORAGE_FAILURE
    assert "Could not read survey state" in caplog.text
    store.submit_final_answers.assert_not_called()


@pytest.mark.parametrize("operation", ["is_completed", "is_open"])
def test_invalid_store_state_fails_safely(operation, caplog):
    store = create_autospec(SurveyStateStore, instance=True)
    store.is_completed.return_value = False
    store.is_open.return_value = True
    getattr(store, operation).return_value = None

    with caplog.at_level(logging.ERROR):
        result = SurveyStateService(store).get_status("survey", "participant")

    assert result is SurveyOutcome.STORAGE_FAILURE
    assert "Could not read survey state" in caplog.text


@pytest.mark.parametrize(
    "outcome",
    [SurveyOutcome.SUBMITTED, SurveyOutcome.COMPLETED, SurveyOutcome.CLOSED],
)
def test_submission_uses_atomic_store_operation(outcome):
    store = create_autospec(SurveyStateStore, instance=True)
    store.submit_final_answers.return_value = outcome
    answers = {"answer": "example"}

    result = SurveyStateService(store).submit_final_answers(
        "survey", "participant", answers
    )

    assert result is outcome
    store.submit_final_answers.assert_called_once_with("survey", "participant", answers)
    store.is_open.assert_not_called()
    store.is_completed.assert_not_called()


def test_submission_storage_failure_is_explicit(caplog):
    store = create_autospec(SurveyStateStore, instance=True)
    store.submit_final_answers.side_effect = SurveyStorageError(
        "unknown commit outcome"
    )

    with caplog.at_level(logging.ERROR):
        result = SurveyStateService(store).submit_final_answers("survey", "person", {})

    assert result is SurveyOutcome.STORAGE_FAILURE
    assert "Could not determine survey submission outcome" in caplog.text


def test_invalid_store_submission_outcome_is_not_treated_as_success():
    store = create_autospec(SurveyStateStore, instance=True)
    store.submit_final_answers.return_value = SurveyOutcome.ELIGIBLE

    with pytest.raises(ValueError, match="Invalid submission outcome"):
        SurveyStateService(store).submit_final_answers("survey", "person", {})


def test_closed_after_status_check_cannot_submit(fake_store):
    store = fake_store
    service = SurveyStateService(store)
    assert service.get_status("survey", "participant") is SurveyOutcome.ELIGIBLE
    store.open = False

    assert (
        service.submit_final_answers("survey", "participant", {"answer": "first"})
        is SurveyOutcome.CLOSED
    )
    assert store.submissions == {}


def test_completed_remains_locked_after_closing_and_reopening(fake_store):
    store = fake_store
    service = SurveyStateService(store)
    assert (
        service.submit_final_answers("survey", "participant", {"answer": "original"})
        is SurveyOutcome.SUBMITTED
    )

    store.open = False
    assert service.get_status("survey", "participant") is SurveyOutcome.COMPLETED
    assert (
        service.submit_final_answers("survey", "participant", {"answer": "changed"})
        is SurveyOutcome.COMPLETED
    )
    store.open = True
    assert service.get_status("survey", "participant") is SurveyOutcome.COMPLETED
    assert (
        service.submit_final_answers("survey", "participant", {"answer": "changed"})
        is SurveyOutcome.COMPLETED
    )
    assert store.submissions[("survey", "participant")] == {"answer": "original"}


@pytest.mark.parametrize(
    ("template", "heading"),
    [
        ("already_completed.html", "Already completed"),
        ("survey_closed.html", "Survey closed"),
    ],
)
def test_status_template_uses_ons_layout(app, template, heading):
    with app.test_request_context():
        page = render_template(template)

    assert f"<h1>{heading}</h1>" in page
    assert 'class="ons-header' in page
    assert 'class="ons-footer' in page
    assert 'class="ons-panel' in page
