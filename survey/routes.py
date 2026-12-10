import logging
import re
from functools import wraps

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from survey.csrf import csrf_token_is_valid
from survey.drafts import DraftStorageError
from survey.journey import (
    JourneyUnavailable,
    ParticipantNotSignedIn,
    current_journey,
    session_identity,
)
from survey.questions import QUESTIONS
from survey.survey_integration import (
    check_participant_status,
    service_unavailable_response,
    sign_in_required_response,
    status_response,
    submit_questionnaire,
)
from survey.survey_state import SurveyOutcome, error_types

logger = logging.getLogger(__name__)

bp = Blueprint("survey", __name__)

# Pages that show or accept a participant's answers. Every response from
# them, including redirects and error pages, must not be cached.
JOURNEY_ENDPOINTS = {
    "survey.question",
    "survey.check_answers",
    "survey.confirmation",
    "survey.sign_out",
    "survey.signed_out",
}
# Set in the cleared session only after the server confirmed revocation.
SIGNED_OUT = "_signed_out"
QUESTION_KEYS = tuple(question_data["key"] for question_data in QUESTIONS)
# Only the values the radios send: "0" to "10", with no signs, spaces,
# leading zeros, decimals or non-ASCII digits.
ANSWER_PATTERN = re.compile(r"[0-9]|10")


def parse_answer(raw: object) -> int | None:
    """Return the answer as a whole number from 0 to 10, or None if invalid."""
    if isinstance(raw, str) and ANSWER_PATTERN.fullmatch(raw):
        return int(raw)
    return None


def is_valid_answer(value: object) -> bool:
    return type(value) is int and 0 <= value <= 10


def first_unanswered(drafts: dict) -> int | None:
    """Return the number of the first question without a valid answer."""
    for number, key in enumerate(QUESTION_KEYS, start=1):
        if not is_valid_answer(drafts.get(key)):
            return number
    return None


def _journey_or_refusal(check_status):
    """Return (journey, None) to continue, or (None, response) to refuse."""
    try:
        journey = current_journey()
    except ParticipantNotSignedIn:
        return None, sign_in_required_response()
    except JourneyUnavailable as exc:
        # The messages are fixed strings from survey/journey.py, with no values.
        logger.error("Participant journey unavailable: %s", exc)
        return None, service_unavailable_response()
    if request.method == "POST" and not csrf_token_is_valid():
        abort(400)
    if check_status:
        response = check_participant_status(
            journey.service, journey.survey_id, journey.participant_id
        )
        if response is not None:
            return None, response
    return journey, None


def participant_page(check_status=True):
    """Run the view only for a signed-in participant in a working journey.

    The view receives the Journey.
    """

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            journey, refusal = _journey_or_refusal(check_status)
            if refusal is not None:
                return refusal
            try:
                return view(journey, *args, **kwargs)
            except DraftStorageError as exc:
                logger.error(
                    "Could not read or save draft answers (%s)", error_types(exc)
                )
                return service_unavailable_response()

        return wrapper

    return decorator


@bp.after_request
def never_cache_journey_pages(response):
    if request.endpoint in JOURNEY_ENDPOINTS:
        response.headers["Cache-Control"] = "no-store"
    return response


@bp.before_request
def note_signed_in_participant():
    """Decide whether this page shows "Sign out". Display only.

    Needs only a usable session and the identity provider, not the survey or
    draft storage, so the homepage and the service-unavailable page show it
    too. Access to participant pages is still checked by current_journey().
    """
    g.participant_signed_in = False
    if request.endpoint in ("survey.sign_out", "survey.signed_out"):
        return
    try:
        _identity, participant_id = session_identity()
    except JourneyUnavailable:
        return
    g.participant_signed_in = participant_id is not None


@bp.app_context_processor
def sign_out_control():
    """Show the sign-out control only to a verified, signed-in participant."""
    return {"show_sign_out": g.get("participant_signed_in", False)}


@bp.get("/")
def index():
    return render_template("index.html")


# Statutory content pages, linked from the footer of every page (base.html).
# Anyone can read them: they need no sign-in and no survey storage. They only
# render a template, so they never write to the session or the draft answers.
# A signed-in participant still sees Sign out (note_signed_in_participant).
@bp.get("/accessibility-statement")
def accessibility_statement():
    return render_template("content/accessibility_statement.html")


@bp.get("/privacy-notice")
def privacy_notice():
    return render_template("content/privacy_notice.html")


@bp.get("/cookies")
def cookies():
    return render_template("content/cookies.html")


@bp.route("/questions/<int:number>", methods=["GET", "POST"])
@participant_page()
def question(journey, number):
    if number < 1 or number > len(QUESTIONS):
        abort(404)

    drafts = journey.drafts.get_answers(journey.survey_id, journey.participant_id)
    # Earlier questions must be answered before later ones.
    missing = first_unanswered(drafts)
    if missing is not None and number > missing:
        return redirect(url_for("survey.question", number=missing))

    question_data = QUESTIONS[number - 1]
    has_error = False

    if request.method == "POST":
        answer = parse_answer(request.form.get("answer"))
        if answer is None:
            has_error = True
        else:
            journey.drafts.save_answer(
                journey.survey_id, journey.participant_id, question_data["key"], answer
            )
            drafts[question_data["key"]] = answer
            changing = request.args.get("change") == "1"
            if number == len(QUESTIONS) or (
                changing and first_unanswered(drafts) is None
            ):
                return redirect(url_for("survey.check_answers"))
            return redirect(url_for("survey.question", number=number + 1))

    radios = [
        {
            "id": f"answer-{value}",
            "value": value,
            "label": {
                "text": (
                    f"0 – {question_data['low']}"
                    if value == 0
                    else f"10 – {question_data['high']}" if value == 10 else str(value)
                )
            },
        }
        for value in range(11)
    ]

    return (
        render_template(
            "question.html",
            question=question_data,
            number=number,
            total=len(QUESTIONS),
            radios=radios,
            selected=drafts.get(question_data["key"]),
            has_error=has_error,
        ),
        400 if has_error else 200,
    )


@bp.route("/check-answers", methods=["GET", "POST"])
@participant_page()
def check_answers(journey):
    drafts = journey.drafts.get_answers(journey.survey_id, journey.participant_id)
    # Check the whole questionnaire again before showing or submitting it.
    missing = first_unanswered(drafts)
    if missing is not None:
        return redirect(url_for("survey.question", number=missing))
    answers = {key: drafts[key] for key in QUESTION_KEYS}

    if request.method == "POST":
        # Only the saved drafts are submitted, never values posted with this form.
        outcome = submit_questionnaire(
            journey.service, journey.survey_id, journey.participant_id, answers
        )
        if outcome is SurveyOutcome.SUBMITTED:
            try:
                journey.drafts.clear(journey.survey_id, journey.participant_id)
            except DraftStorageError as exc:
                # The submission is saved; a leftover draft is never used again.
                logger.error(
                    "Could not clear draft answers after submission (%s)",
                    error_types(exc),
                )
            return redirect(url_for("survey.confirmation"))
        # COMPLETED, CLOSED or STORAGE_FAILURE. Drafts are kept for a retry.
        return status_response(outcome)

    groups = [
        {
            "rows": [
                {
                    "itemsList": [
                        {
                            "title": question_data["text"],
                            "valueList": [{"text": str(answers[question_data["key"]])}],
                            "actions": [
                                {
                                    "url": url_for(
                                        "survey.question", number=number, change=1
                                    ),
                                    "text": "Change",
                                }
                            ],
                        }
                    ]
                }
            ]
        }
        for number, question_data in enumerate(QUESTIONS, start=1)
    ]
    return render_template(
        "check_answers.html",
        summaries=[{"groups": groups}],
    )


@bp.get("/confirmation")
@participant_page(check_status=False)
def confirmation(journey):
    outcome = journey.service.get_status(journey.survey_id, journey.participant_id)
    if outcome is SurveyOutcome.COMPLETED:
        return render_template("confirmation.html")
    if outcome is SurveyOutcome.ELIGIBLE:
        # Nothing has been submitted, so there is nothing to confirm.
        return redirect(url_for("survey.check_answers"))
    return status_response(outcome)


@bp.route("/sign-out", methods=["GET", "POST"])
def sign_out():
    """GET asks for confirmation; only a POST with the form token signs out."""
    try:
        identity, participant_id = session_identity()
    except JourneyUnavailable as exc:
        logger.error("Sign-out unavailable: %s", exc)
        return service_unavailable_response()

    if request.method == "GET":
        if participant_id is None:
            return sign_in_required_response()
        return render_template("sign_out.html")

    if not csrf_token_is_valid():
        abort(400)
    if participant_id is None:
        # Nobody is signed in, so there is no sign-out to confirm.
        session.clear()
        return sign_in_required_response()
    # Revoke the server-side session first, so a replayed copy of the old
    # cookie is refused. Any exception means revocation is not confirmed.
    try:
        identity.end_session()
        revoked = True
    except Exception as exc:
        logger.error("Could not revoke the session on sign-out (%s)", error_types(exc))
        revoked = False
    # Either way, this browser stops holding the session and its form token.
    session.clear()
    if revoked:
        session[SIGNED_OUT] = True
        response = redirect(url_for("survey.signed_out"), code=303)
    else:
        response = make_response(render_template("sign_out_failed.html"), 503)
    # Only this origin's HTTP cache. Cookies and storage are not cleared this
    # way: "cookies" applies to the whole registrable domain, which could sign
    # people out of other services on a shared domain (docs/data-privacy.md).
    response.headers["Clear-Site-Data"] = '"cache"'
    return response


@bp.get("/signed-out")
def signed_out():
    """Confirm sign-out only straight after a successful one."""
    if not current_app.secret_key or not session.pop(SIGNED_OUT, False):
        return redirect(url_for("survey.index"))
    return render_template("signed_out.html")
