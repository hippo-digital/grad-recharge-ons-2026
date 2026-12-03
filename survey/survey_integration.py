"""Helpers for authenticated routes owned by the authentication and survey teams."""

from collections.abc import Mapping

from flask import Response, make_response, render_template

from survey.survey_state import SurveyOutcome, SurveyStateService


def status_response(outcome: SurveyOutcome) -> Response | None:
    """Render a terminal status or return None for the caller to continue."""
    if outcome is SurveyOutcome.COMPLETED:
        response = make_response(render_template("already_completed.html"), 200)
    elif outcome is SurveyOutcome.CLOSED:
        response = make_response(render_template("survey_closed.html"), 403)
    elif outcome is SurveyOutcome.STORAGE_FAILURE:
        response = make_response("Survey status is temporarily unavailable.", 503)
    elif outcome in (SurveyOutcome.ELIGIBLE, SurveyOutcome.SUBMITTED):
        return None
    else:
        raise ValueError("Unexpected survey outcome")
    response.headers["Cache-Control"] = "no-store"
    return response


def check_participant_status(
    service: SurveyStateService, survey_id: str, participant_id: str
) -> Response | None:
    """Call after authentication with the trusted participant_id."""
    return status_response(service.get_status(survey_id, participant_id))


def submit_questionnaire(
    service: SurveyStateService,
    survey_id: str,
    participant_id: str,
    answers: Mapping[str, object],
) -> SurveyOutcome:
    """Submit four validated answers; the caller owns question validation."""
    if len(answers) != 4 or any(not isinstance(key, str) or not key for key in answers):
        raise ValueError("Exactly four named questionnaire answers are required")
    return service.submit_final_answers(survey_id, participant_id, answers)
