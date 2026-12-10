"""Sign in with a participant ID and access code."""

import logging

from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from pymongo.errors import PyMongoError

from survey.auth.identity import SESSION_KEY
from survey.auth.participants import authenticate
from survey.csrf import csrf_token_is_valid
from survey.journey import MIN_SECRET_KEY_LENGTH
from survey.survey_integration import service_unavailable_response

logger = logging.getLogger(__name__)

bp = Blueprint("auth", __name__)

# The sign-in link holds the access code. Don't send it to other sites in the
# Referer header, and don't cache the page.
PRIVATE_HEADERS = {"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


def participants_collection():
    # Imported here so the database is only contacted when someone signs in.
    from survey.database import connect_to_mongodb

    return connect_to_mongodb()["participants"]


def sessions_available() -> bool:
    secret_key = current_app.config.get("SECRET_KEY")
    return isinstance(secret_key, str) and len(secret_key) >= MIN_SECRET_KEY_LENGTH


def render_sign_in(participant_id="", access_code="", error=None, status=200):
    page = render_template(
        "sign_in.html",
        participant_id=participant_id,
        access_code=access_code,
        error=error,
    )
    return page, status, PRIVATE_HEADERS


@bp.get("/sign-in")
def sign_in():
    if not sessions_available():
        return service_unavailable_response()
    # The sign-in link fills in the form. The participant still clicks the
    # button, so email link scanners that open links don't sign anyone in.
    return render_sign_in(
        participant_id=request.args.get("participant_id", ""),
        access_code=request.args.get("access_code", ""),
    )


@bp.post("/sign-in")
def submit_sign_in():
    if not sessions_available():
        return service_unavailable_response()
    if not csrf_token_is_valid():
        abort(400)

    participant_id = request.form.get("participant_id", "").strip()
    access_code = request.form.get("access_code", "").strip()

    if not participant_id or not access_code:
        return render_sign_in(
            participant_id,
            access_code,
            error="Enter your participant ID and access code.",
            status=400,
        )

    try:
        participant = authenticate(
            participants_collection(), participant_id, access_code
        )
    except PyMongoError as exc:
        # Log the error type only: driver messages can include connection details.
        logger.error("Could not check sign-in details (%s)", type(exc).__name__)
        return service_unavailable_response()

    if not participant:
        return render_sign_in(
            participant_id,
            error="The participant ID or access code is not correct.",
            status=400,
        )

    # A new session, so nothing from before sign-in carries over.
    session.clear()
    session[SESSION_KEY] = participant["participant_id"]
    # The questionnaire shows "Already completed" or "Survey closed" when
    # needed. The redirect also removes the access code from the address bar.
    return redirect(url_for("survey.question", number=1))
