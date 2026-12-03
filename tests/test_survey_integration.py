from unittest.mock import create_autospec

import pytest

from survey.survey_integration import (
    check_participant_status,
    status_response,
    submit_questionnaire,
)
from survey.survey_state import SurveyOutcome, SurveyStateService


@pytest.mark.parametrize(
    ("outcome", "code", "text"),
    [
        (SurveyOutcome.COMPLETED, 200, "Already completed"),
        (SurveyOutcome.CLOSED, 403, "Survey closed"),
        (SurveyOutcome.STORAGE_FAILURE, 503, "temporarily unavailable"),
    ],
)
def test_terminal_outcomes_render_without_routes(app, outcome, code, text):
    service = create_autospec(SurveyStateService, instance=True)
    service.get_status.return_value = outcome
    with app.test_request_context():
        response = check_participant_status(service, "survey", "participant")
    assert response.status_code == code
    assert text in response.get_data(as_text=True)
    assert response.headers["Cache-Control"] == "no-store"
    service.get_status.assert_called_once_with("survey", "participant")


@pytest.mark.parametrize("outcome", [SurveyOutcome.ELIGIBLE, SurveyOutcome.SUBMITTED])
def test_nonterminal_outcomes_leave_navigation_to_caller(outcome):
    assert status_response(outcome) is None


def test_submit_four_validated_answers():
    service = create_autospec(SurveyStateService, instance=True)
    service.submit_final_answers.return_value = SurveyOutcome.SUBMITTED
    answers = {"q1": 1, "q2": 2, "q3": 3, "q4": 4}
    assert (
        submit_questionnaire(service, "survey", "participant", answers)
        is SurveyOutcome.SUBMITTED
    )
    service.submit_final_answers.assert_called_once_with(
        "survey", "participant", answers
    )


@pytest.mark.parametrize(
    "answers",
    [{}, {"q1": 1, "q2": 2, "q3": 3}, {"": 0, "q2": 2, "q3": 3, "q4": 4}],
)
def test_submit_rejects_wrong_answer_shape(answers):
    service = create_autospec(SurveyStateService, instance=True)
    with pytest.raises(ValueError, match="four named"):
        submit_questionnaire(service, "survey", "participant", answers)
    service.submit_final_answers.assert_not_called()


ANSWERS = {"q1": 7, "q2": 8, "q3": 3, "q4": 6}


def test_closed_survey_blocks_entry_and_rejects_final_save(app, fake_store):
    service = SurveyStateService(fake_store)
    fake_store.open = False

    with app.test_request_context():
        entry = check_participant_status(service, "survey", "participant")
        outcome = submit_questionnaire(service, "survey", "participant", ANSWERS)
        save = status_response(outcome)

    assert entry.status_code == 403
    assert outcome is SurveyOutcome.CLOSED
    assert save.status_code == 403
    assert "Survey closed" in save.get_data(as_text=True)
    assert fake_store.submissions == {}


def test_survey_closed_between_entry_and_final_save_is_rejected(app, fake_store):
    service = SurveyStateService(fake_store)

    with app.test_request_context():
        assert check_participant_status(service, "survey", "participant") is None
        fake_store.open = False
        outcome = submit_questionnaire(service, "survey", "participant", ANSWERS)

    assert outcome is SurveyOutcome.CLOSED
    assert fake_store.submissions == {}


def test_duplicate_final_save_shows_already_completed_and_keeps_answers(
    app, fake_store
):
    service = SurveyStateService(fake_store)
    changed = {"q1": 0, "q2": 0, "q3": 0, "q4": 0}

    with app.test_request_context():
        first = submit_questionnaire(service, "survey", "participant", ANSWERS)
        second = submit_questionnaire(service, "survey", "participant", changed)
        save = status_response(second)
        entry = check_participant_status(service, "survey", "participant")

    assert (first, second) == (SurveyOutcome.SUBMITTED, SurveyOutcome.COMPLETED)
    assert save.status_code == 200
    assert "Already completed" in save.get_data(as_text=True)
    assert entry.status_code == 200
    assert fake_store.submissions == {("survey", "participant"): ANSWERS}


def test_completion_is_per_participant(app, fake_store):
    service = SurveyStateService(fake_store)
    submit_questionnaire(service, "survey", "first", ANSWERS)

    with app.test_request_context():
        assert check_participant_status(service, "survey", "second") is None
    assert (
        submit_questionnaire(service, "survey", "second", ANSWERS)
        is SurveyOutcome.SUBMITTED
    )
