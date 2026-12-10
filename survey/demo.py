"""Local-development demonstration of survey state and submission lockout.

Registered only when SURVEY_DEMO_ENABLED is set and the app runs in debug or
testing mode. It uses an in-memory store with fictional participants and never
connects to MongoDB. It is not the participant journey: Farah owns
authentication and Sadeed owns the questionnaire.
"""

import hmac
import logging
import os
import secrets
from collections.abc import Mapping
from threading import Lock

from flask import (
    Blueprint,
    Flask,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    url_for,
)

from survey.survey_integration import (
    check_participant_status,
    status_response,
    submit_questionnaire,
)
from survey.survey_state import SurveyOutcome, SurveyStateService

logger = logging.getLogger(__name__)

DEMO_SURVEY_ID = "demo-wellbeing"
EXTENSION_KEY = "survey_demo"
LOOPBACK_ADDRESSES = {"127.0.0.1", "::1"}
PROXY_HEADERS = (
    "X-Forwarded-For",
    "X-Forwarded-Host",
    "X-Forwarded-Proto",
    "Forwarded",
)

PARTICIPANTS = {
    "demo-participant-a": "Participant A (fictional)",
    "demo-participant-b": "Participant B (fictional)",
    "demo-participant-c": "Participant C (fictional)",
}

QUESTIONS = {
    "life_satisfaction": "Overall, how satisfied are you with your life nowadays?",
    "worthwhile": (
        "Overall, to what extent do you feel that the things you do in your life "
        "are worthwhile?"
    ),
    "happiness": "Overall, how happy did you feel yesterday?",
    "anxiety": (
        "On a scale where 0 is not at all anxious and 10 is completely anxious, "
        "overall, how anxious did you feel yesterday?"
    ),
}

SAMPLE_ANSWERS = {"life_satisfaction": 7, "worthwhile": 8, "happiness": 6, "anxiety": 3}
CHANGED_ANSWERS = {
    "life_satisfaction": 2,
    "worthwhile": 2,
    "happiness": 2,
    "anxiety": 9,
}


class DemoSurveyStateStore:
    """Thread-safe in-memory SurveyStateStore for the demonstration only."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._open = True
            self._submissions: dict[tuple[str, str], dict[str, object]] = {}

    def set_open(self, survey_id: str, is_open: bool) -> None:
        with self._lock:
            self._open = is_open

    def is_open(self, survey_id: str) -> bool:
        with self._lock:
            return self._open

    def is_completed(self, survey_id: str, participant_id: str) -> bool:
        with self._lock:
            return (survey_id, participant_id) in self._submissions

    def submitted_answers(
        self, survey_id: str, participant_id: str
    ) -> dict[str, object] | None:
        with self._lock:
            answers = self._submissions.get((survey_id, participant_id))
            return dict(answers) if answers is not None else None

    def submit_final_answers(
        self, survey_id: str, participant_id: str, answers: Mapping[str, object]
    ) -> SurveyOutcome:
        with self._lock:
            key = (survey_id, participant_id)
            if key in self._submissions:
                return SurveyOutcome.COMPLETED
            if not self._open:
                return SurveyOutcome.CLOSED
            self._submissions[key] = dict(answers)
            return SurveyOutcome.SUBMITTED


class DemoState:
    def __init__(self) -> None:
        self.store = DemoSurveyStateStore()
        self.service = SurveyStateService(self.store)
        self.csrf_token = secrets.token_urlsafe(32)
        self.participant_id = next(iter(PARTICIPANTS))

    def reset(self) -> None:
        self.store.reset()
        self.participant_id = next(iter(PARTICIPANTS))


bp = Blueprint("survey_demo", __name__, url_prefix="/demo")


def init_demo(app: Flask) -> None:
    """Register the demonstration only when explicitly enabled in development."""
    if not app.config.get("SURVEY_DEMO_ENABLED"):
        return
    if not (app.debug or app.testing):
        logger.warning(
            "SURVEY_DEMO_ENABLED is ignored because the app is not in debug mode"
        )
        return
    app.extensions[EXTENSION_KEY] = DemoState()
    app.register_blueprint(bp)


def _state() -> DemoState:
    return current_app.extensions[EXTENSION_KEY]


@bp.before_request
def restrict_to_local_development():
    if not (current_app.debug or current_app.testing):
        abort(404)
    if request.remote_addr not in LOOPBACK_ADDRESSES:
        abort(404)
    # A port forwarder or proxy on this computer (for example GitHub
    # Codespaces) makes remote requests arrive from 127.0.0.1. Refuse them.
    if os.environ.get("CODESPACES") == "true" or any(
        header in request.headers for header in PROXY_HEADERS
    ):
        abort(404)
    if request.method == "POST":
        token = request.form.get("csrf_token", "")
        if not hmac.compare_digest(token, _state().csrf_token):
            abort(400, "Missing or invalid demonstration form token.")


@bp.after_request
def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.context_processor
def demo_context():
    state = _state()
    return {
        "csrf_token": state.csrf_token,
        "survey_demo_banner": {
            "variants": "red",
            "title": "Development demonstration",
            "description": (
                "This is not the real participant journey. It uses fictional "
                "participants and in-memory data that is lost when the server stops."
            ),
            "link": {
                "url": url_for("survey_demo.dashboard"),
                "text": "Back to demonstration controls",
            },
        },
    }


@bp.get("/")
def dashboard():
    state = _state()
    participants = [
        {
            "id": participant_id,
            "name": name,
            "completed": state.store.is_completed(DEMO_SURVEY_ID, participant_id),
        }
        for participant_id, name in PARTICIPANTS.items()
    ]
    return render_template(
        "demo/dashboard.html",
        survey_open=state.store.is_open(DEMO_SURVEY_ID),
        participants=participants,
        current=state.participant_id,
        current_name=PARTICIPANTS[state.participant_id],
        current_answers=state.store.submitted_answers(
            DEMO_SURVEY_ID, state.participant_id
        ),
        questions=QUESTIONS,
        sample_answers=SAMPLE_ANSWERS,
        changed_answers=CHANGED_ANSWERS,
        message=request.args.get("message"),
    )


@bp.post("/survey-state")
def set_survey_state():
    state = request.form.get("state")
    if state not in ("open", "closed"):
        abort(400, "State must be open or closed.")
    _state().store.set_open(DEMO_SURVEY_ID, state == "open")
    return redirect(url_for(".dashboard", message=f"Survey {state}."))


@bp.post("/participant")
def select_participant():
    participant_id = request.form.get("participant_id")
    if participant_id not in PARTICIPANTS:
        abort(400, "Unknown demonstration participant.")
    _state().participant_id = participant_id
    return redirect(
        url_for(".dashboard", message=f"Now acting as {PARTICIPANTS[participant_id]}.")
    )


@bp.post("/reset")
def reset():
    _state().reset()
    return redirect(url_for(".dashboard", message="Demonstration data reset."))


@bp.get("/questionnaire")
def questionnaire():
    state = _state()
    response = check_participant_status(
        state.service, DEMO_SURVEY_ID, state.participant_id
    )
    if response is not None:
        return response
    return _render_questionnaire(SAMPLE_ANSWERS, errors={})


@bp.post("/questionnaire")
def submit():
    state = _state()
    answers, errors = _parse_answers(request.form)
    if errors:
        return _render_questionnaire(request.form, errors), 400

    outcome = submit_questionnaire(
        state.service, DEMO_SURVEY_ID, state.participant_id, answers
    )
    if outcome is SurveyOutcome.SUBMITTED:
        return redirect(url_for(".confirmation"))
    return status_response(outcome)


@bp.get("/confirmation")
def confirmation():
    state = _state()
    answers = state.store.submitted_answers(DEMO_SURVEY_ID, state.participant_id)
    if answers is None:
        return redirect(url_for(".questionnaire"))
    return render_template(
        "demo/confirmation.html",
        participant_name=PARTICIPANTS[state.participant_id],
        questions=QUESTIONS,
        answers=answers,
    )


def _parse_answers(
    form: Mapping[str, str],
) -> tuple[dict[str, int], dict[str, str]]:
    answers: dict[str, int] = {}
    errors: dict[str, str] = {}
    for key in QUESTIONS:
        value = form.get(key, "").strip()
        if value.isdigit() and 0 <= int(value) <= 10:
            answers[key] = int(value)
        else:
            errors[key] = "Enter a whole number from 0 to 10"
    return answers, errors


def _render_questionnaire(values: Mapping[str, object], errors: dict[str, str]):
    return render_template(
        "demo/questionnaire.html",
        participant_name=PARTICIPANTS[_state().participant_id],
        questions=QUESTIONS,
        values=values,
        errors=errors,
    )
